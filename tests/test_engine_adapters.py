"""Exercise the adapter boundaries without loading production weights or a GPU."""

import contextlib
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image
from app.config import settings
from app.core.task_manager import TaskCancelledError, task_manager
from app.core.residency import inspect_components
from app.services.bs_roformer import bs_roformer_service
from app.services.flux3_klein import flux3_klein_service
from app.services.minimax_h3 import minimax_h3_service
from app.services.qwen3_asr_client import qwen3_asr_client
from app.core.vram_manager import vram_manager
from app.schemas.flux3_klein import Flux3KleinRequest
from app.schemas.bs_roformer import BSRoFormerRequest

try:
    import torch
except ImportError:
    torch = None


@unittest.skipUnless(torch is not None, "requires CPU PyTorch")
class AdapterTests(unittest.TestCase):
    def test_physical_storage_counts_tied_weights_and_rejects_partial(self):
        layer = torch.nn.Linear(4, 2)
        state = inspect_components({"a": layer, "b": layer})
        self.assertTrue(state["in_ram"])
        self.assertEqual(state["device_bytes"]["cpu"], 40)
        self.assertIn("pid", state["process"])
        for other in (None, torch.nn.Linear(4, 2, device="meta")):
            state = inspect_components({"a": layer, "b": other})
            self.assertFalse(state["in_vram"] or state["in_ram"])

    def test_lazy_file_storage_is_copied_once_for_tied_views(self):
        from app.core.residency import materialize_cpu_weights
        from array import array

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mapped.bin"
            path.write_bytes(array("f", [2, 3, 4, 5]).tobytes())
            base = torch.from_file(str(path), shared=False, size=4, dtype=torch.float32)
            net = torch.nn.Module()
            net.a = torch.nn.Parameter(base[:2])
            net.b = torch.nn.Parameter(base[1:])
            ptr = base.data_ptr()
            with patch("app.core.residency._file_mappings", return_value=([ptr], [ptr + 16])):
                self.assertEqual(inspect_components({"net": net})["device_detail"], "ssd_mapped")
                materialize_cpu_weights({"net": net})
                self.assertTrue(inspect_components({"net": net})["in_ram"])
            self.assertEqual(net.b.tolist(), [3, 4, 5])
            self.assertEqual(net.a.untyped_storage().data_ptr(), net.b.untyped_storage().data_ptr())
            self.assertNotEqual(net.a.data_ptr(), ptr)
            del base

    def test_forced_alignment_preserves_original_words_and_rejects_mismatches(self):
        from app.workers.asr_daemon import _source_words

        rows = [
            dict(text="café", start_time=0, end_time=0.6),
            dict(text="noir", start_time=0.6, end_time=1.2),
        ]
        self.assertEqual([r["text"] for r in _source_words("«Café, noir!»", rows)], ["«Café,", "noir!»"])
        with self.assertRaises(ValueError):
            _source_words("different words", rows)

    def test_asr_request_borrows_same_aligner_and_restores_parameters_on_cancel(self):
        from app.workers import asr_daemon as d

        state = d.DaemonState()

        def wrapper():
            model = torch.nn.Module()
            model.thinker = torch.nn.Linear(1, 1)
            return types.SimpleNamespace(
                model=model, max_new_tokens=99, max_inference_batch_size=3, forced_aligner=None
            )

        asr, aligner = wrapper(), wrapper()
        aligner.get_supported_languages = lambda: ["English"]
        state.asr_model, state.aligner_model = asr, aligner
        state.asr_device = "cpu"
        event = threading.Event()
        calls = []

        def transcribe(**kwargs):
            calls.append((asr.forced_aligner is aligner, asr.max_new_tokens, kwargs["return_time_stamps"]))
            asr.model.thinker(torch.zeros(1))
            return [types.SimpleNamespace(language="English", text="example", time_stamps=[])]

        asr.transcribe = transcribe
        req = dict(
            cmd="transcribe",
            request_id="one",
            audio_path="fixture",
            max_new_tokens=27,
            max_inference_batch_size=1,
            with_timestamps=True,
            language="English",
        )
        with (
            patch.object(state, "require", side_effect=lambda k: getattr(state, k + "_model")),
            patch.object(d, "_send"),
            patch.object(d, "_asr_windows", return_value=([([0], 0, 0.1)], 16000, lambda langs: langs[0])),
        ):
            self.assertEqual(d.execute(state, req, event)["text"], "example")
            original = asr.model.thinker.weight

            def abort(**kwargs):
                event.set()
                asr.model.thinker(torch.zeros(1))
                self.fail("engine continued after cancellation")

            asr.transcribe = abort
            with self.assertRaises(InterruptedError):
                d.execute(state, req, event)
            self.assertIs(asr.model.thinker.weight, original)
            self.assertIs(state.aligner_model, aligner)
            self.assertIsNone(asr.forced_aligner)
            self.assertEqual((asr.max_new_tokens, asr.max_inference_batch_size), (99, 3))
            self.assertEqual(len(asr.model.thinker._forward_pre_hooks), 0)
        self.assertEqual(calls, [(True, 27, True)])

    def test_roformer_config_is_per_request_and_window_hook_removes_on_cancel(self):
        engine = types.SimpleNamespace(
            model_run=torch.nn.Linear(1, 1),
            model_data_cfgdict=types.SimpleNamespace(audio=types.SimpleNamespace(sample_rate=44100)),
            clear_file_specific_paths=lambda: None,
        )
        sep = types.SimpleNamespace(model_instance=engine)
        sep.separate = lambda _, **kw: engine.model_run(torch.zeros(1))
        original = engine.model_run
        with patch.object(bs_roformer_service, "_separator", sep):
            for overlap in (4, 12, 8):
                req = BSRoFormerRequest(
                    audio="fixture", output_format="mp3", mdxc_params={"overlap": overlap}
                )
                bs_roformer_service._separate(req, "fixture", "source", None)
                self.assertEqual(engine.overlap, overlap)
                self.assertIs(engine.model_run, original)
            with patch.object(task_manager, "check_cancelled", side_effect=TaskCancelledError()):
                with self.assertRaises(TaskCancelledError):
                    bs_roformer_service._separate(req, "fixture", "source", "owned")
            self.assertEqual(len(original._forward_pre_hooks), 0)

    def test_l4_hooks_require_physical_promotion_and_are_removed_on_demotion(self):
        pipe = types.SimpleNamespace()

        class Part:
            device = "cpu"
            _hf_hook = None

            def modules(self):
                return [self]

            def to(self, device):
                self.device = device

        parts = {name: Part() for name in ("transformer", "vae", "text_encoder")}
        vars(pipe).update(parts)

        class Manager:
            def enable_auto_cpu_offload(self, device, offload_strategy):
                for part in parts.values():
                    part._hf_hook = offload_strategy

            def disable_auto_cpu_offload(self):
                for part in parts.values():
                    part._hf_hook = None

        def physical(devices):
            only = {part.device for part in devices.values()}
            return dict(
                in_vram=only == {"cuda"},
                in_ram=only == {"cpu"},
                device_detail=str(only),
                evidence_status="verified" if len(only) == 1 else "mixed",
            )

        svc = flux3_klein_service
        with contextlib.ExitStack() as stack:
            for key, value in (
                ("_pipe", pipe),
                ("_manager", Manager()),
                ("_offload_mode", False),
            ):
                stack.enter_context(patch.object(svc, key, value))
            stack.enter_context(patch.object(svc, "_should_use_cpu_offload", return_value=True))
            stack.enter_context(patch.object(torch.cuda, "is_available", return_value=True))
            stack.enter_context(patch("app.services.flux3_klein.inspect_components", side_effect=physical))
            stack.enter_context(patch("app.services.flux3_klein.free_cuda_memory"))
            for _ in range(10):
                svc.load()
                self.assertTrue(svc.probe_state()["in_vram"])
                parts["vae"].to("cpu")
                self.assertFalse(svc.probe_state()["in_vram"])
                with self.assertRaisesRegex(Exception, "手动"):
                    parts["vae"]._hf_hook()
                svc.load_to_ram()
                self.assertTrue(svc.probe_state()["in_ram"])
                self.assertEqual(sum(svc.probe_state()["hook_counts"].values()), 0)

    def test_asr_window_offsets_and_real_audio_progress(self):
        from app.workers import asr_daemon as d

        thinker = torch.nn.Linear(1, 1)
        base = types.SimpleNamespace(
            model=types.SimpleNamespace(thinker=thinker),
            max_new_tokens=7,
            max_inference_batch_size=4,
            forced_aligner=None,
        )
        aligner = types.SimpleNamespace(
            model=types.SimpleNamespace(thinker=thinker), get_supported_languages=lambda: ["English"]
        )
        base.transcribe = lambda **kw: [
            types.SimpleNamespace(
                text="z", language="English", time_stamps=[dict(text="z", start_time=0.25, end_time=0.5)]
            )
            for _ in kw["audio"]
        ]
        state = d.DaemonState()
        state.require = lambda target: base if target == "asr" else aligner
        req = dict(
            cmd="transcribe",
            audio_path="audio",
            request_id="r",
            max_new_tokens=6,
            max_inference_batch_size=1,
            with_timestamps=True,
            language="English",
        )
        with (
            patch.object(
                d, "_asr_windows", return_value=([([1], 0, 30), ([2], 30, 5)], 16000, lambda langs: langs[0])
            ),
            patch.object(d, "_send") as send,
        ):
            result = d.execute(state, req, threading.Event())
        self.assertEqual([t["start_time"] for t in result["timestamps"]], [0.25, 30.25])
        self.assertEqual(result["text"], "zz")
        self.assertEqual(
            [c.args[0]["progress_pct"] for c in send.call_args_list if "progress_pct" in c.args[0]][-1], 100
        )
        self.assertIsNone(base.forced_aligner)

    def test_flux_attaches_to_actual_scheduler_step_without_replaying_failed_graph(self):
        seen = []

        class Scheduler:
            def step(self):
                return None

        class Pipe:
            scheduler = Scheduler()

            def __call__(self, **kwargs):
                seen.append(kwargs["max_sequence_length"])
                for _ in range(kwargs["num_inference_steps"]):
                    self.scheduler.step()
                return [Image.new("RGB", (2, 2))]

        pipe = Pipe()
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(settings, "tmp_dir", Path(tmp)),
            patch.object(flux3_klein_service, "_pipe", pipe),
            patch.object(vram_manager, "acquire", side_effect=lambda *a, **kw: contextlib.nullcontext()),
        ):
            req = Flux3KleinRequest(prompt="fixture", num_inference_steps=3, max_sequence_length=384)
            result = flux3_klein_service.generate("fixture", req, "")
            self.assertEqual(len(result["images"]), 1)
            self.assertEqual(seen, [384])
            self.assertNotIn("step", vars(pipe.scheduler))

            def stop(stage, progress_pct=None):
                if "(1/3" in stage:
                    raise TypeError("unexpected engine error")

            with patch.object(vram_manager, "set_stage", side_effect=stop):
                with self.assertRaisesRegex(TypeError, "engine error"):
                    flux3_klein_service.generate("fixture", req, "")
            self.assertEqual(seen, [384, 384])
            self.assertNotIn("step", vars(pipe.scheduler))


class ComfyTests(unittest.TestCase):
    @unittest.skipUnless(torch is not None, "requires CPU PyTorch")
    def test_custom_node_imports_under_comfys_own_app_package(self):
        import importlib.util

        fake_comfy = types.ModuleType("comfy")
        modules = {
            "comfy": fake_comfy,
            "server": MagicMock(),
            "aiohttp": MagicMock(),
            "app.config": None,
            "app.core.residency": None,
        }
        for key in ("sd", "utils", "model_management"):
            part = types.ModuleType("comfy." + key)
            setattr(fake_comfy, key, part)
            modules["comfy." + key] = part
        with patch.dict(sys.modules, modules):
            path = settings.app_root / "app/workers/comfy_residency/__init__.py"
            spec = importlib.util.spec_from_file_location("fixture_comfy_gateway_node", path)
            extension = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(extension)
            self.assertIn("GatewayH3Weights", extension.NODE_CLASS_MAPPINGS)
            self.assertEqual(extension.state()["device_detail"], "unloaded")

    def test_prompt_scoped_progress_and_history(self):
        import websocket

        service = minimax_h3_service
        ids = {}
        response = MagicMock(ok=True)

        def post(url, json, timeout):
            ids.update(json)
            response.json.return_value = {"prompt_id": json["prompt_id"]}
            return response

        ws = MagicMock()
        ws.recv.side_effect = lambda: json.dumps(
            {"type": "progress", "data": {"prompt_id": ids["prompt_id"], "node": "1", "value": 1, "max": 4}}
        )
        history = MagicMock()
        history.json.side_effect = lambda: {ids["prompt_id"]: {"status": {"status_str": "success"}}}
        with (
            patch.object(websocket, "create_connection", return_value=ws) as connect,
            patch("app.services.minimax_h3.requests.post", side_effect=post),
            patch("app.services.minimax_h3.requests.get", return_value=history),
            patch.object(service, "service_status", return_value="running"),
            patch.object(vram_manager, "set_stage") as stage,
        ):
            result = service._render({"1": {"class_type": "Sampler"}}, "task")
            self.assertEqual(result["status"]["status_str"], "success")
            self.assertIn(ids["client_id"], connect.call_args.args[0])
            stage.assert_called_with("Sampler · 1/4 步", 25)
            ws.close.assert_called_once()

    def test_interrupt_is_targeted(self):
        with (
            patch.object(minimax_h3_service, "service_status", return_value="running"),
            patch("app.services.minimax_h3.requests.post") as send,
        ):
            minimax_h3_service._interrupt_comfy("own-id")
            self.assertEqual(
                [c.kwargs["json"] for c in send.call_args_list],
                [{"delete": ["own-id"]}, {"prompt_id": "own-id"}],
            )


class DaemonControlTests(unittest.TestCase):
    def test_independent_reader_can_probe_and_cancel_blocking_request(self):
        import textwrap

        client = qwen3_asr_client
        stub = textwrap.dedent("""
            import json,sys
            def send(**fields): print(json.dumps(fields),flush=True)
            send(ok=True,event="ready",protocol=2)
            for line in sys.stdin:
                req=json.loads(line)
                rid=req.get("request_id")
                if req["cmd"]=="transcribe": send(event="progress",request_id=rid,stage="busy")
                elif req["cmd"]=="cancel": send(ok=False,request_id=rid,error="stopped")
                elif req["cmd"]=="shutdown": break
                else: send(ok=True,request_id=rid,data={"alive":True})
        """)
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fixture.py"
            script.write_text(stub, encoding="utf8")
            hooks = {}
            entered = threading.Event()
            errors = []

            def register(tid, hook):
                if hook:
                    hooks[tid] = hook

            with (
                patch.object(settings, "asr_python", os.environ.get("TEST_ASR_PYTHON", sys.executable)),
                patch.object(settings, "asr_daemon_script", script),
                patch.object(task_manager, "set_cancel_hook", side_effect=register),
                patch.object(
                    vram_manager, "set_stage", side_effect=lambda stage, progress_pct=None: entered.set()
                ),
            ):
                try:
                    client._rpc({"cmd": "preload_asr_ram"})

                    def run():
                        try:
                            client._rpc({"cmd": "transcribe", "task_id": "own"})
                        except Exception as exc:
                            errors.append(str(exc))

                    worker = threading.Thread(target=run)
                    worker.start()
                    self.assertTrue(entered.wait(4))
                    self.assertTrue(client._rpc({"cmd": "probe", "target": "aligner"})["alive"])
                    hooks["own"]()
                    worker.join(3)
                    self.assertEqual(errors, ["stopped"])
                    self.assertTrue(client._rpc({"cmd": "probe", "target": "aligner"})["alive"])
                finally:
                    client.stop_daemon()

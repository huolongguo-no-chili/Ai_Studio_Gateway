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

    def test_file_backed_cpu_storage_is_accepted_without_duplicating_ram(self):
        from array import array

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mapped.bin"
            path.write_bytes(array("f", [2, 3, 4, 5]).tobytes())
            base = torch.from_file(str(path), shared=False, size=4, dtype=torch.float32)
            net = torch.nn.Module()
            net.a = torch.nn.Parameter(base[:2])
            net.b = torch.nn.Parameter(base[1:])
            ptr = base.data_ptr()
            state = inspect_components({"net": net})
            self.assertTrue(state["in_ram"])
            self.assertEqual(state["device_detail"], "cpu")
            self.assertEqual(state["device_bytes"]["cpu"], 16)
            self.assertEqual(net.a.data_ptr(), ptr)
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

    def test_l4_managed_hooks_survive_cpu_return_and_disarm_on_manual_demotion(self):
        parts = {name: torch.nn.Linear(1, 1) for name in ("transformer", "vae", "text_encoder")}
        pipe = types.SimpleNamespace(**parts)

        class Manager:
            def enable_auto_cpu_offload(self, device):
                self.model_hooks = []
                for model in parts.values():
                    hook = types.SimpleNamespace(execution_device=device)
                    model._hf_hook = hook
                    self.model_hooks.append(types.SimpleNamespace(model=model, hook=hook))

            def disable_auto_cpu_offload(self):
                for model in parts.values():
                    del model._hf_hook
                self.model_hooks = None

        svc = flux3_klein_service
        with (
            patch.object(svc, "_pipe", pipe),
            patch.object(svc, "_manager", Manager()),
            patch.object(svc, "_offload_mode", False),
            patch.object(svc, "_should_use_cpu_offload", return_value=True),
            patch.object(torch.cuda, "is_available", return_value=True),
            patch("app.services.flux3_klein.free_cuda_memory"),
        ):
            original = pipe.transformer.weight
            for _ in range(3):
                self.assertFalse(svc.probe_state()["in_vram"])
                svc.load()
                armed = svc.probe_state()
                self.assertEqual(
                    (armed["in_vram"], armed["in_ram"], armed["device_detail"]),
                    (True, False, "cuda:auto_offload"),
                )
                self.assertEqual(armed["physical_device_detail"], "cpu")
                with patch.object(svc, "_should_use_cpu_offload", return_value=False):
                    self.assertFalse(svc.probe_state()["in_vram"])
                with patch.object(pipe.vae._hf_hook, "execution_device", "cuda:1"):
                    self.assertFalse(svc.probe_state()["in_vram"])
                with patch.object(pipe.vae, "_hf_hook", None):
                    self.assertFalse(svc.probe_state()["in_vram"])
                svc.load_to_ram()
                self.assertTrue(svc.probe_state()["in_ram"])
                self.assertFalse(any(hasattr(model, "_hf_hook") for model in parts.values()))
            self.assertIs(original, pipe.transformer.weight)

    def test_overlapping_aligner_uses_native_times_retains_words_and_checks_cancellation(self):
        from app.workers.asr_daemon import _align_transcript

        words = ["W" + str(i) + ("," if i % 3 == 0 else "!") for i in range(34)]
        waveform = torch.arange(68 * 10)
        calls = []
        aligner = types.SimpleNamespace()
        aligner.aligner_processor = types.SimpleNamespace(
            encode_timestamp=lambda text, lang: ([w[:-1].lower() for w in text.split()], "")
        )
        shifted = False

        def align(audio, text, language):
            samples, rate = audio
            offset = samples[0].item() / rate
            calls.append((offset, len(samples) / rate))
            result = []
            for word in text.split():
                native = 2 * int(word[1:-1]) + 0.25 - offset
                if shifted and offset:
                    native += 1.5
                bound = lambda point: min(len(samples) / rate, max(0, point))
                result.append(
                    dict(text=word[:-1].lower(), start_time=bound(native), end_time=bound(native + 0.6))
                )
            return [result]

        aligner.align = align
        event = threading.Event()

        def check():
            if event.is_set():
                raise InterruptedError()

        def run(progress):
            return _align_transcript(aligner, waveform, 10, " ".join(words), "English", check, progress)

        measures = []
        rows = run(lambda _, done, total: measures.append((done, total)))
        self.assertEqual([r["text"] for r in rows], words)
        self.assertEqual([r["start_time"] for r in rows], [2 * i + 0.25 for i in range(34)])
        self.assertTrue(all(length <= 30 for _, length in calls))
        self.assertEqual(measures, [(24, 68), (48, 68), (68, 68)])
        calls.clear()
        with self.assertRaises(InterruptedError):
            run(lambda *args: event.set())
        self.assertEqual(len(calls), 1)
        event.clear()
        shifted = True
        jitter_rows = run(lambda *args: None)
        self.assertEqual([r["text"] for r in jitter_rows], words)
        self.assertEqual(jitter_rows, sorted(jitter_rows, key=lambda r: (r["start_time"], r["end_time"])))
        # 30 秒内短音频应直接走单次原生调用，不拆滑窗
        calls.clear()
        shifted = False
        short_rows = _align_transcript(
            aligner, torch.arange(12 * 10), 10, " ".join(words[:5]), "English", check, lambda *_: None
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual([r["text"] for r in short_rows], words[:5])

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
        batches = []

        def transcribe(**kw):
            batches.append(len(kw["audio"]))
            return [
                types.SimpleNamespace(
                    text="z", language="English", time_stamps=[dict(text="z", start_time=0.25, end_time=0.5)]
                )
                for _ in kw["audio"]
            ]

        base.transcribe = transcribe
        state = d.DaemonState()
        state.require = lambda target: base if target == "asr" else aligner
        req = dict(
            cmd="transcribe",
            audio_path="audio",
            request_id="r",
            max_new_tokens=6,
            max_inference_batch_size=12,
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
        self.assertEqual(batches, [1, 1])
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

            # The pinned Comfy API can offload the UNET after VAEDecode. Its manual GPU target persists.
            extension.compact = True
            mm = fake_comfy.model_management
            mm.minimum_inference_memory = lambda: 2 * 1024**3
            mm.get_torch_device = lambda: torch.device("cuda:0")
            mm.current_loaded_models = []

            def load_native(patches, **_):
                mm.current_loaded_models[:] = [
                    types.SimpleNamespace(model=m, device=m.load_device) for m in patches
                ]

            mm.load_models_gpu = MagicMock(side_effect=load_native)
            mm.unload_all_models = MagicMock()
            mm.unload_model_and_clones = MagicMock()

            def make_patcher():
                return types.SimpleNamespace(
                    model=torch.nn.Linear(1, 1), load_device=torch.device("cpu"), unpatch_model=MagicMock()
                )

            unet = make_patcher()
            extension.weights.update(
                unet=unet,
                clip=types.SimpleNamespace(patcher=make_patcher()),
                audio=types.SimpleNamespace(patcher=make_patcher()),
                video=types.SimpleNamespace(patcher=make_patcher()),
                lora={"weight": torch.tensor([1.0])},
            )
            self.assertTrue(extension.state()["in_ram"])
            for _ in range(2):
                armed = extension.transition("vram", False)
                self.assertEqual((armed["in_vram"], armed["device_detail"]), (True, "comfyui:managed_vram"))
                self.assertEqual(armed["physical_device_detail"], "cpu")
                mm.current_loaded_models.clear()  # Decoder reclaimed the UNET GPU allocation.
                self.assertIs(extension.GatewayH3Weights().get(0)[0], unet)
                with patch.object(unet, "load_device", torch.device("cpu")):
                    self.assertFalse(extension.state()["in_vram"])
                mm.load_models_gpu.assert_called_with([unet], force_full_load=False)
                self.assertTrue(extension.transition("ram", False)["in_ram"])
                with self.assertRaisesRegex(RuntimeError, "显存"):
                    extension.GatewayH3Weights().get(0)
            self.assertEqual(mm.unload_all_models.call_count, 2)
            with patch.object(mm, "load_models_gpu"), self.assertRaisesRegex(RuntimeError, "登记"):
                extension.transition("vram", False)
            self.assertFalse(extension.state()["in_vram"])
            unloaded = extension.transition("unloaded", False)
            self.assertEqual((unloaded["in_ram"], unloaded["in_vram"], unloaded["device_detail"]), (False, False, "unloaded"))
            self.assertEqual(extension.weights, {})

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

    def test_a100_40gb_uses_managed_vram_and_80gb_uses_highvram(self):
        from app.core.model_cache import disk_sync_manager
        from app.errors import GatewayError

        # 42.94 GiB five-piece weights cannot fit in 40 GiB A100 VRAM; must use managed mode (<48 GiB).
        h3_state = {
            "in_ram": True,
            "in_vram": False,
            "device_detail": "cpu",
            "device_bytes": {"cpu": 46109933616},
            "managed_activation_bytes": 2 * 1024**3,
        }
        with patch.object(
            vram_manager,
            "get_gpu_stats",
            return_value={"cuda_available": True, "vram_total_gb": 40.0, "vram_free_gb": 39.1},
        ):
            vram_manager._capacity("minimax_h3", "vram", h3_state)

        # >=48 GiB card (e.g. A100 80G) requires full weight headroom.
        with patch.object(
            vram_manager,
            "get_gpu_stats",
            return_value={"cuda_available": True, "vram_total_gb": 80.0, "vram_free_gb": 39.1},
        ):
            with self.assertRaises(GatewayError) as ctx:
                vram_manager._capacity("minimax_h3", "vram", h3_state)
            self.assertEqual(ctx.exception.code, "vram_insufficient")

        # Verify ComfyUI launch flags: 40G -> compact=1 & no --highvram; 80G -> compact=0 & --highvram.
        for total_gb, want_highvram, want_compact in ((40.0, False, "1"), (80.0, True, "0")):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                comfy_dir = root / "ComfyUI"
                (comfy_dir / "custom_nodes").mkdir(parents=True)
                snap_dir = root / "snap"
                for rel in settings.model_specs["minimax_h3"].required_files:
                    p = snap_dir / rel
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(b"ok")
                proc = MagicMock()
                proc.poll.return_value = None
                alive_seq = iter([False, True])
                with (
                    patch.object(minimax_h3_service, "_comfy_proc", None),
                    patch.object(minimax_h3_service, "_is_comfy_alive", side_effect=lambda: next(alive_seq)),
                    patch.object(settings, "comfy_dir", comfy_dir),
                    patch.object(settings, "tmp_dir", root / "tmp"),
                    patch.object(settings, "comfy_log_path", root / "comfy.log"),
                    patch.object(disk_sync_manager, "resolve_local_model_dir", return_value=snap_dir),
                    patch.object(
                        vram_manager,
                        "get_gpu_stats",
                        return_value={"cuda_available": True, "vram_total_gb": total_gb, "vram_free_gb": total_gb - 1},
                    ),
                    patch("app.services.minimax_h3.subprocess.Popen", return_value=proc) as popen,
                ):
                    minimax_h3_service.ensure_comfy_running()
                    cmd = popen.call_args.args[0]
                    env = popen.call_args.kwargs["env"]
                    self.assertEqual("--highvram" in cmd, want_highvram)
                    self.assertEqual(env["AI_STUDIO_H3_COMPACT"], want_compact)


class DaemonControlTests(unittest.TestCase):
    def test_broken_control_channel_reaps_only_the_owned_daemon(self):
        client = qwen3_asr_client
        proc = MagicMock()
        proc.poll.return_value = None
        with (
            patch.object(client, "_proc", proc),
            patch.object(client, "_start_daemon_locked", return_value=proc),
            patch.object(client, "_send", side_effect=BrokenPipeError()),
            patch.object(client, "_terminate_locked") as terminate,
        ):
            with self.assertRaisesRegex(Exception, "管道已关闭"):
                client._rpc({"cmd": "transcribe"})
            terminate.assert_called_once_with()
            self.assertFalse(client._pending)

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

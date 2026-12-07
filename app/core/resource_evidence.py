"""Single-GPU peak observations for a workload and engine-owned tensor evidence."""

import contextlib
import json
import math
import shutil
import subprocess
import threading


def gpu_processes():
    smi = shutil.which("nvidia-smi")
    if not smi:
        return []
    try:
        raw = subprocess.check_output(
            [smi, "--query-compute-apps=pid,used_gpu_memory", "--format=csv,noheader,nounits"],
            timeout=2,
            text=True,
            stderr=subprocess.DEVNULL,
        )
        return [
            dict(pid=int(pid), used_mib=float(mib))
            for pid, mib in (line.split(",") for line in raw.splitlines())
        ]
    except (ValueError, OSError, subprocess.SubprocessError):
        return []


def workload_key(model, details, gpu):
    resolved = details.get("_resolved", {})
    keys = (
        "width",
        "height",
        "frame_length",
        "max_new_tokens",
        "max_sequence_length",
        "batch_size",
        "num_images",
        "enable_audio",
        "with_timestamps",
    )
    shape = {key: resolved.get(key, details.get(key)) for key in keys}
    shape["mdxc_params"] = details.get("mdxc_params")
    if model == "hy_mt3":
        n = max((len(t) for t in details.get("texts") or [details.get("text") or ""]), default=0)
        shape["input_chars_bucket"] = 2 ** math.ceil(math.log2(max(1, n)))
    return json.dumps([model, gpu, shape], sort_keys=True)


@contextlib.contextmanager
def sample_usage(read, observation):
    stop = threading.Event()
    initial = read()
    low = initial["vram_free_gb"]

    def sample():
        nonlocal low
        while not stop.wait(1):
            low = min(low, read()["vram_free_gb"])

    thread = threading.Thread(target=sample, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
        low = min(low, read()["vram_free_gb"])
        observation.update(
            gpu=initial["gpu_name"],
            free_before_gib=initial["vram_free_gb"],
            observed_extra_gib=max(0, initial["vram_free_gb"] - low),
            sample_interval_sec=1,
        )

"""轻量检测引擎所持权重的真实物理设备与字节分布（零张量拷贝、零 /proc/self/maps 遍历）。"""

from collections import Counter
from pathlib import Path
import os
import sys


def process_evidence():
    data = {"pid": os.getpid()}
    try:
        fields = Path("/proc/self/smaps_rollup").read_text().splitlines()
        data.update(
            {
                k.lower() + "_bytes": int(v.split()[0]) * 1024
                for k, v in (s.split(":", 1) for s in fields if ":" in s)
                if k in ("Pss", "Rss")
            }
        )
    except (OSError, ValueError):
        pass
    torch = sys.modules.get("torch")
    if torch is not None and torch.cuda.is_initialized():
        data.update(cuda_allocated=torch.cuda.memory_allocated(), cuda_reserved=torch.cuda.memory_reserved())
    return data


def _physical_tensors(tensor):
    # Quantized wrapper subclasses expose the tensors holding packed weights and scales.
    flatten = getattr(tensor, "__tensor_flatten__", None)
    if flatten:
        names, _ = flatten()
        for name in names:
            yield from _physical_tensors(getattr(tensor, name))
    else:
        yield tensor


def _tensors(module):
    for method in ("parameters", "buffers"):
        iterator = getattr(module, method, None)
        if iterator:
            for tensor in iterator():
                yield from _physical_tensors(tensor)


def inspect_components(components):
    if not components:
        return dict(
            in_vram=False, in_ram=False, device_detail="unloaded", evidence_status="verified", components={}
        )
    evidence = {}
    types = {}
    totals = Counter()
    seen = set()
    complete = True
    for name, module in components.items():
        devices = Counter()
        dtypes = set()
        local = set()
        for tensor in _tensors(module):
            dtypes.add(str(tensor.dtype))
            device = str(tensor.device)
            if device == "meta":
                continue
            storage = tensor.untyped_storage()
            key = (device, storage._cdata)
            size = storage.nbytes()
            if not size:
                continue
            if key not in local:
                devices[device] += size
                local.add(key)
            if key not in seen:
                totals[device] += size
                seen.add(key)
        evidence[name] = dict(devices)
        types[name] = sorted(dtypes)
        complete &= bool(devices)
    cpu = complete and all(d == "cpu" for d in totals)
    gpu = complete and all(d.startswith("cuda") for d in totals)
    location = "cuda" if gpu else "cpu" if cpu else "mixed" if complete else "unknown"
    return dict(
        in_vram=gpu,
        in_ram=cpu,
        device_detail=location,
        components=evidence,
        device_bytes=dict(totals),
        dtypes=types,
        process=process_evidence(),
        evidence_status="verified" if cpu or gpu else "mixed" if complete else "unknown",
    )


def managed_state(state, device_detail, armed):
    """表达小显存卡受管动态显存态（保留底层真实物理组件分布供诊断）。"""
    state["physical_device_detail"] = state["device_detail"]
    complete = bool(state["components"]) and all(
        devices and set(devices) <= {"cpu", "cuda:0"} for devices in state["components"].values()
    )
    ready = bool(armed and complete)
    state.update(
        in_vram=ready,
        in_ram=False,
        evidence_status="verified" if ready else "unknown",
        device_detail=device_detail if ready else "managed:unverified",
    )
    return state

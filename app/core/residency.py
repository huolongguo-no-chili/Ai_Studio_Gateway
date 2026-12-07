"""Inspect engine-owned weight storage without allocating or moving tensors."""

from bisect import bisect_right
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


def _file_mappings():
    """Linux maps identify weight storage still backed by a file on the SSD."""
    if not sys.platform.startswith("linux"):
        return [], []
    ranges = []
    for line in Path("/proc/self/maps").read_text().splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) == 6 and fields[5].startswith("/") and not fields[5].startswith("/dev/"):
            lo, hi = fields[0].split("-")
            ranges.append((int(lo, 16), int(hi, 16)))
    return [lo for lo, _ in ranges], [hi for _, hi in ranges]


def _mapped(storage, ranges):
    ptr = storage.data_ptr()
    starts, ends = ranges
    index = bisect_right(starts, ptr) - 1
    return index >= 0 and ptr < ends[index]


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


def materialize_cpu_weights(components):
    """Detach lazy file mappings while preserving parameter objects, tied views and offsets."""
    import torch

    ranges = _file_mappings()
    if not ranges[0]:
        return
    copies = {}
    with torch.inference_mode():
        for module in components.values():
            for tensor in _tensors(module):
                if tensor.device.type != "cpu":
                    continue
                storage = tensor.untyped_storage()
                if not _mapped(storage, ranges):
                    continue
                key = storage._cdata
                if key not in copies:
                    copies[key] = (storage, storage.clone())
                tensor.set_(copies[key][1], tensor.storage_offset(), tensor.size(), tensor.stride())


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
    ranges = _file_mappings()
    mapped_bytes = 0
    for name, module in components.items():
        devices = Counter()
        dtypes = set()
        local = set()
        for tensor in _tensors(module):
            dtypes.add(str(tensor.dtype))
            device = str(tensor.device)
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
                if device == "cpu" and _mapped(storage, ranges):
                    mapped_bytes += size
        evidence[name] = dict(devices)
        types[name] = sorted(dtypes)
        complete &= bool(devices)
    cpu = complete and not mapped_bytes and all(d == "cpu" for d in totals)
    gpu = complete and all(d.startswith("cuda") for d in totals)
    location = (
        "cuda"
        if gpu
        else "cpu"
        if cpu
        else "ssd_mapped"
        if mapped_bytes
        else "mixed"
        if complete
        else "unknown"
    )
    return dict(
        in_vram=gpu,
        in_ram=cpu,
        device_detail=location,
        components=evidence,
        device_bytes=dict(totals),
        file_mapped_bytes=mapped_bytes,
        dtypes=types,
        process=process_evidence(),
        evidence_status="verified" if cpu or gpu else "mixed" if complete else "unknown",
    )


def managed_state(state, device_detail, armed):
    """Express manual engine readiness separately from the measured tensor locations."""
    state["physical_device_detail"] = state["device_detail"]
    complete = bool(state["components"]) and all(
        devices and set(devices) <= {"cpu", "cuda:0"} for devices in state["components"].values()
    )
    ready = bool(armed and complete and not state.get("file_mapped_bytes"))
    state.update(
        in_vram=ready,
        in_ram=False,
        evidence_status="verified" if ready else "unknown",
        device_detail=device_detail if ready else "managed:unverified",
    )
    return state

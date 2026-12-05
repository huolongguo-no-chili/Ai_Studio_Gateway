import sys, json, dataclasses, torch
from qwen_asr import Qwen3ASRModel

def to_serializable(obj):
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, (list, tuple)):
        return [to_serializable(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): to_serializable(v) for k, v in obj.items()}
    if dataclasses.is_dataclass(obj):
        return to_serializable(dataclasses.asdict(obj))
    if hasattr(obj, "__dict__"):
        return to_serializable(vars(obj))
    return str(obj)

def main():
    req = json.loads(sys.argv[1])
    kwargs = dict(dtype=torch.bfloat16, device_map="cuda:0", max_new_tokens=req.get("max_new_tokens", 1024))
    if req.get("return_timestamps", True):
        kwargs["forced_aligner"] = req["aligner_dir"]
        kwargs["forced_aligner_kwargs"] = dict(dtype=torch.bfloat16, device_map="cuda:0")
    model = Qwen3ASRModel.from_pretrained(req["asr_dir"], **kwargs)
    results = model.transcribe(
        audio=[req["audio_path"]],
        language=req.get("language") or None,
        return_time_stamps=req.get("return_timestamps", True),
    )
    r = results[0]
    out = {
        "language": getattr(r, "language", None),
        "text": getattr(r, "text", ""),
        "timestamps": to_serializable(getattr(r, "time_stamps", None)),
    }
    print("===ASR_JSON_START===")
    print(json.dumps(out, ensure_ascii=False))
    print("===ASR_JSON_END===")

if __name__ == "__main__":
    main()

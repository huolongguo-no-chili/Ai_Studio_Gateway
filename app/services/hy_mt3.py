"""tencent/Hy-MT3-7B 多语种翻译服务（单条与批量推理、官方术语表与上下文模板）。"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

from app.config import settings
from app.core.model_cache import disk_sync_manager
from app.core.task_manager import TaskCancelledError, task_manager
from app.core.vram_manager import free_cuda_memory, free_ram_memory, vram_manager
from app.errors import GatewayError
from app.schemas.hy_mt3 import HyMT3Request

logger = logging.getLogger("gateway.service.hy_mt3")

CHINESE_LANG_TOKENS = {
    "chinese",
    "traditional chinese",
    "simplified chinese",
    "zh",
    "zh-cn",
    "zh-tw",
    "zh-hans",
    "zh-hant",
    "中文",
    "简体中文",
    "繁体中文",
    "汉语",
}

ZH_LANG_NAME_MAP = {
    "chinese": "简体中文",
    "simplified chinese": "简体中文",
    "traditional chinese": "繁体中文",
    "english": "英语",
    "japanese": "日语",
    "korean": "韩语",
    "french": "法语",
    "german": "德语",
    "spanish": "西班牙语",
    "portuguese": "葡萄牙语",
    "italian": "意大利语",
    "russian": "俄语",
    "arabic": "阿拉伯语",
    "thai": "泰语",
    "vietnamese": "越南语",
    "indonesian": "印度尼西亚语",
    "malay": "马来语",
    "turkish": "土耳其语",
    "dutch": "荷兰语",
    "polish": "波兰语",
    "czech": "捷克语",
    "swedish": "瑞典语",
    "danish": "丹麦语",
    "finnish": "芬兰语",
    "greek": "希腊语",
    "hebrew": "希伯来语",
    "ukrainian": "乌克兰语",
    "filipino": "菲律宾语",
    "persian": "波斯语",
    "hindi": "印地语",
    "burmese": "缅甸语",
    "khmer": "高棉语",
    "cantonese": "粤语",
}


class HyMT3Service:
    """Tencent Hy-MT3-7B 翻译推理与显存热驻留服务。"""

    def __init__(self) -> None:
        self._model: Any = None
        self._tokenizer: Any = None
        self._device: Optional[str] = None
        vram_manager.register_model(
            model_id="hy_mt3",
            loader=self.load,
            unloader=self.unload,
            ram_loader=self.load_to_ram,
            ram_unloader=self.unload,
            state_probe=self.probe_state,
        )

    def probe_state(self) -> Dict[str, Any]:
        """真实探测 Hy-MT3-7B 模型权重张量当前所在物理设备（cuda 或 cpu）。"""
        if self._model is None or self._tokenizer is None:
            return {"in_vram": False, "in_ram": False, "device_detail": "unloaded"}
        try:
            dev_type = next(self._model.parameters()).device.type
        except Exception:
            dev_type = "cuda" if (self._device or "").startswith("cuda") else "cpu"
        if dev_type == "cuda":
            return {"in_vram": True, "in_ram": False, "device_detail": "cuda:0"}
        return {"in_vram": False, "in_ram": True, "device_detail": "cpu:ram"}

    def load(self) -> None:
        """从系统内存将 Hy-MT3-7B 秒迁至 GPU 显存（严禁跳过内存直接读盘）。"""
        import torch

        if self._model is None or self._tokenizer is None:
            raise GatewayError(
                code="ram_required",
                message="Tencent Hy-MT3-7B 尚未入驻系统内存，请先点击「入驻内存」",
                status_code=409,
            )
        target_dev = "cuda:0" if torch.cuda.is_available() else "cpu"
        if self._device != target_dev and target_dev.startswith("cuda"):
            vram_manager.set_stage("从系统内存迁入 GPU 显存", progress_pct=45.0)
            self._model.to(target_dev)
            self._device = target_dev
            vram_manager.set_stage("Hy-MT3-7B 显存就绪", progress_pct=96.0)
            logger.info("Tencent Hy-MT3-7B 已从系统内存秒迁至 GPU 显存")

    def load_to_ram(self) -> None:
        """将 Hy-MT3-7B 从本地高速磁盘读入（或从 GPU 显存退回）系统内存 CPU RAM。"""
        import torch
        from transformers import AutoModelForCausalLM, AutoTokenizer

        if self._model is not None and self._tokenizer is not None:
            if self._device != "cpu":
                vram_manager.set_stage("将 Hy-MT3-7B 从显存退回内存", progress_pct=45.0)
                self._model.to("cpu")
                self._device = "cpu"
                free_cuda_memory()
                vram_manager.set_stage("Hy-MT3-7B 已退回内存", progress_pct=95.0)
                logger.info("Tencent Hy-MT3-7B 已从 GPU 显存撤回至系统内存 (RAM)")
            return

        local_dir = disk_sync_manager.resolve_local_model_dir("hy_mt3")
        mt_dir = str(local_dir)
        vram_manager.set_stage("[1/2] 从本地磁盘加载分词器", progress_pct=15.0)
        tokenizer = AutoTokenizer.from_pretrained(mt_dir)
        tokenizer.padding_side = "left"
        if tokenizer.pad_token_id is None and tokenizer.eos_token_id is not None:
            tokenizer.pad_token = tokenizer.eos_token

        vram_manager.set_stage("[2/2] 从本地磁盘加载 7B 权重至系统内存", progress_pct=35.0)
        dtype = torch.bfloat16 if torch.cuda.is_available() else torch.float32
        try:
            model = AutoModelForCausalLM.from_pretrained(
                mt_dir, dtype=dtype, low_cpu_mem_usage=True, device_map="cpu"
            )
        except TypeError:
            model = AutoModelForCausalLM.from_pretrained(
                mt_dir, torch_dtype=dtype, low_cpu_mem_usage=True, device_map="cpu"
            )
        model.eval()

        self._tokenizer = tokenizer
        self._model = model
        self._device = "cpu"
        vram_manager.set_stage("Hy-MT3-7B 内存就绪", progress_pct=96.0)
        logger.info("Tencent Hy-MT3-7B 已从本地 SSD 常驻系统内存 (RAM)")

    def unload(self) -> None:
        self._model = None
        self._tokenizer = None
        self._device = None
        free_cuda_memory()
        free_ram_memory()

    @staticmethod
    def _is_chinese_involved(source_lang: Optional[str], target_lang: str) -> bool:
        t = target_lang.strip().lower()
        s = (source_lang or "").strip().lower()
        return (t in CHINESE_LANG_TOKENS or "中文" in t) or (
            s in CHINESE_LANG_TOKENS or "中文" in s
        )

    @classmethod
    def build_prompt(
        cls,
        source_text: str,
        target_lang: str,
        source_lang: Optional[str] = None,
        glossary: Optional[Dict[str, str]] = None,
        context: Optional[str] = None,
        format_type: str = "plain",
    ) -> str:
        """按 Tencent Hy-MT3 官方文档构建中/英文指令、格式结构锁定、术语干预与背景上下文 Prompt。"""
        use_zh = cls._is_chinese_involved(source_lang, target_lang)
        parts: List[str] = []

        if use_zh:
            zh_target = ZH_LANG_NAME_MAP.get(target_lang.strip().lower(), target_lang.strip())
            zh_source = (
                ZH_LANG_NAME_MAP.get(source_lang.strip().lower(), source_lang.strip())
                if source_lang
                else ""
            )
            if context and context.strip():
                parts.append(f"【背景信息】\n{context.strip()}")
            if glossary:
                lines = [f"{k} 翻译成 {v}" for k, v in glossary.items() if k and v]
                if lines:
                    parts.append("参考下面的翻译：\n" + "\n".join(lines))

            if format_type == "srt":
                parts.append(
                    f"将以下{zh_source}SRT字幕文本翻译为{zh_target}。必须严格保留所有序号、时间戳格式（如 00:00:00,000 --> 00:00:00,000）和换行符不变，仅翻译字幕对白内容，不要额外解释：\n{source_text}"
                )
            elif format_type == "json":
                parts.append(
                    f"将以下{zh_source}JSON数据中的面向用户文本字段翻译为{zh_target}。严格保持JSON键名、结构、括号、缩进及数字布尔值不变，仅输出合法JSON，不要额外解释：\n{source_text}"
                )
            elif format_type in ("html", "markdown"):
                fmt_upper = format_type.upper()
                parts.append(
                    f"将以下{zh_source}{fmt_upper}内容中的可见文本翻译为{zh_target}。严格保持所有标签、属性、占位符和结构语法完全不变，不要额外解释：\n{source_text}"
                )
            elif parts:
                parts.append(
                    f"请结合以上信息将以下{zh_source}文本翻译为{zh_target}，注意只需要输出翻译后的结果，不要额外解释：\n{source_text}"
                )
            else:
                parts.append(
                    f"将以下{zh_source}文本翻译为{zh_target}，不要额外解释。\n{source_text}"
                )
        else:
            if context and context.strip():
                parts.append(f"[Background Information]\n{context.strip()}")
            if glossary:
                lines = [f"{k} translates to {v}" for k, v in glossary.items() if k and v]
                if lines:
                    parts.append("Reference the following translations:\n" + "\n".join(lines))
            src_clause = f" from {source_lang}" if source_lang else ""
            if format_type == "srt":
                parts.append(
                    f"Translate the following SRT subtitle segment{src_clause} into {target_lang}. Preserve all numeric index lines, timecode formats (HH:MM:SS,mmm --> HH:MM:SS,mmm), and line breaks exactly. Only translate spoken text, without additional explanation.\n{source_text}"
                )
            elif format_type == "json":
                parts.append(
                    f"Translate all human-readable string values in the following JSON payload{src_clause} into {target_lang}. Do not modify JSON keys, brackets, placeholders, or numeric/boolean values. Output only valid JSON, without additional explanation.\n{source_text}"
                )
            elif format_type in ("html", "markdown"):
                fmt_upper = format_type.upper()
                parts.append(
                    f"Translate the visible text content in the following {fmt_upper} block{src_clause} into {target_lang}. Keep all tags, attributes, links, placeholders, and syntax strictly intact. Output only the translated {fmt_upper}, without additional explanation.\n{source_text}"
                )
            else:
                parts.append(
                    f"Translate the following segment{src_clause} into {target_lang}, without additional explanation.\n{source_text}"
                )

        return "\n\n".join(parts)

    def translate(self, req: HyMT3Request, task_id: Optional[str] = None) -> Dict[str, Any]:
        """执行单条或批量（字幕场景）翻译。"""
        import torch

        t0 = time.perf_counter()
        is_batch = req.texts is not None and len(req.texts) > 0
        source_items: List[str] = list(req.texts) if is_batch else [req.text or ""]
        task_manager.add_event(
            task_id,
            "构建指令",
            f"源语={req.source_lang or '自动检测'} -> 目标语={req.target_lang} · 格式={req.format_type} · 共 {len(source_items)} 条",
        )

        # 空行/纯空白条目原样保留，避免送入 LLM 产生幻觉
        non_empty_indices: List[int] = [
            idx for idx, item in enumerate(source_items) if item.strip()
        ]
        prompts = [
            self.build_prompt(
                source_text=source_items[idx],
                target_lang=req.target_lang,
                source_lang=req.source_lang,
                glossary=req.glossary,
                context=req.context,
                format_type=req.format_type,
            )
            for idx in non_empty_indices
        ]

        translations: List[str] = ["" for _ in source_items]
        translated_non_empty: List[str] = []
        batch_size = 8

        with vram_manager.acquire("hy_mt3", auto_load=False, task_id=task_id):
            task_manager.check_cancelled(task_id)
            task_manager.add_event(task_id, "模型推理", f"Hy-MT3-7B 已就绪（设备 {self._device or 'cuda'}），开始翻译 {len(prompts)} 条非空文本")
            tok = self._tokenizer
            mdl = self._model

            # token 级真中断：收到取消信号后在下一个解码步立即中止
            stopping_criteria = None
            try:
                from transformers import StoppingCriteria, StoppingCriteriaList

                class _CancelStopping(StoppingCriteria):
                    def __call__(self, input_ids: Any, scores: Any, **kwargs: Any) -> bool:
                        return task_manager.is_cancelled(task_id)

                stopping_criteria = StoppingCriteriaList([_CancelStopping()])
            except Exception:
                stopping_criteria = None

            do_sample = req.temperature > 0.0
            gen_kwargs: Dict[str, Any] = {
                "max_new_tokens": req.max_new_tokens,
                "repetition_penalty": req.repetition_penalty,
                "do_sample": do_sample,
                "pad_token_id": tok.pad_token_id
                if tok.pad_token_id is not None
                else tok.eos_token_id,
            }
            if stopping_criteria is not None:
                gen_kwargs["stopping_criteria"] = stopping_criteria
            if do_sample:
                gen_kwargs["temperature"] = req.temperature
                gen_kwargs["top_p"] = req.top_p
                if req.top_k > 0:
                    gen_kwargs["top_k"] = req.top_k

            total_p = max(1, len(prompts))
            for start in range(0, len(prompts), batch_size):
                task_manager.check_cancelled(task_id)
                chunk = prompts[start : start + batch_size]
                done_before = start
                vram_manager.set_stage(
                    f"翻译推理中 ({done_before}/{len(prompts)} 条)",
                    progress_pct=round((done_before / total_p) * 100.0, 1),
                )
                if len(chunk) == 1:
                    enc = tok.apply_chat_template(
                        [{"role": "user", "content": chunk[0]}],
                        tokenize=True,
                        add_generation_prompt=True,
                        return_tensors="pt",
                    )
                    if isinstance(enc, torch.Tensor):
                        input_ids = enc.to(mdl.device)
                        model_inputs: Dict[str, Any] = {"input_ids": input_ids}
                    else:
                        enc = enc.to(mdl.device)
                        input_ids = enc["input_ids"]
                        model_inputs = dict(enc)

                    with torch.inference_mode():
                        out_ids = mdl.generate(**model_inputs, **gen_kwargs)
                    task_manager.check_cancelled(task_id)
                    decoded = tok.decode(
                        out_ids[0, input_ids.shape[-1] :], skip_special_tokens=True
                    ).strip()
                    translated_non_empty.append(decoded)
                else:
                    rendered = [
                        tok.apply_chat_template(
                            [{"role": "user", "content": p}],
                            tokenize=False,
                            add_generation_prompt=True,
                        )
                        for p in chunk
                    ]
                    enc = tok(
                        rendered,
                        return_tensors="pt",
                        padding=True,
                        truncation=False,
                    ).to(mdl.device)
                    input_len = enc["input_ids"].shape[-1]
                    with torch.inference_mode():
                        out_ids = mdl.generate(**enc, **gen_kwargs)
                    task_manager.check_cancelled(task_id)
                    for row in out_ids:
                        decoded = tok.decode(row[input_len:], skip_special_tokens=True).strip()
                        translated_non_empty.append(decoded)
                vram_manager.set_stage(
                    f"翻译推理中 ({min(len(prompts), start + len(chunk))}/{len(prompts)} 条)",
                    progress_pct=round((min(len(prompts), start + len(chunk)) / total_p) * 100.0, 1),
                )

        for pos, result_text in zip(non_empty_indices, translated_non_empty):
            translations[pos] = result_text

        elapsed = round(time.perf_counter() - t0, 2)
        return {
            "model": "hy_mt3",
            "source_lang": req.source_lang,
            "target_lang": req.target_lang,
            "translated_text": translations[0] if not is_batch else None,
            "translations": translations,
            "count": len(translations),
            "elapsed_sec": elapsed,
        }


hy_mt3_service = HyMT3Service()

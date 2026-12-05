/* 模型主题配色、专属图标、元数据参数表与 cURL / Python / TypeScript 实时联动代码生成器 */

window.GATEWAY_SPECS = (() => {
  const MINIMAX_SAMPLERS = [
    "res_multistep",
    "euler",
    "euler_ancestral",
    "dpmpp_2m",
    "dpmpp_2m_sde",
    "dpmpp_sde",
    "dpmpp_3m_sde",
    "heun",
    "heunpp2",
    "uni_pc",
    "uni_pc_bh2",
    "lcm",
    "ddim",
  ];

  const MINIMAX_SCHEDULERS = [
    "simple",
    "beta",
    "normal",
    "karras",
    "exponential",
    "sgm_uniform",
    "ddim_uniform",
    "linear_quadratic",
    "kl_optimal",
  ];

  const QWEN3_ASR_CORE_LANGS = [
    "Chinese", "English", "Cantonese", "Arabic", "German", "French", "Spanish",
    "Portuguese", "Indonesian", "Italian", "Korean", "Russian", "Thai",
    "Vietnamese", "Japanese", "Turkish", "Hindi", "Malay", "Dutch", "Swedish",
    "Danish", "Finnish", "Polish", "Czech", "Filipino", "Persian", "Greek",
    "Hungarian", "Macedonian", "Romanian",
  ];

  const QWEN3_ASR_DIALECTS = [
    "Anhui", "Dongbei", "Fujian", "Gansu", "Guizhou", "Hebei", "Henan",
    "Hubei", "Hunan", "Jiangxi", "Ningxia", "Shandong", "Shaanxi", "Shanxi",
    "Sichuan", "Tianjin", "Yunnan", "Zhejiang",
    "Cantonese (Hong Kong)", "Cantonese (Guangdong)", "Wu", "Minnan",
  ];

  const QWEN3_ALIGNER_LANGS = [
    "Chinese", "English", "Cantonese", "Japanese", "Korean",
    "French", "German", "Italian", "Portuguese", "Russian", "Spanish",
  ];

  const HY_MT3_LANGS = [
    "Chinese", "English", "Japanese", "Korean", "French", "German", "Spanish",
    "Portuguese", "Italian", "Russian", "Arabic", "Thai", "Vietnamese",
    "Indonesian", "Malay", "Turkish", "Dutch", "Polish", "Hindi", "Cantonese",
  ];

  const ICONS = {
    video: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="4" width="20" height="16" rx="2"/><path d="M2 8h20"/><path d="M8 4l2 4"/><path d="M14 4l2 4"/><polygon points="10 12 15 15 10 18 10 12"/></svg>`,
    image: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/></svg>`,
    translate: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 8l6 6"/><path d="M4 14l6-6 2-3"/><path d="M2 5h12"/><path d="M7 2h1"/><path d="M22 22l-5-10-5 10"/><path d="M14 18h6"/></svg>`,
    asr: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="22"/></svg>`,
    align: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="6" x2="20" y2="6"/><line x1="4" y1="12" x2="14" y2="12"/><line x1="4" y1="18" x2="18" y2="18"/><circle cx="18" cy="12" r="2.5"/></svg>`,
    separate: `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12h4l3-7 4 14 3-7h6"/></svg>`,
  };

  const MODELS = {
    minimax_h3: {
      id: "minimax_h3",
      shortName: "MiniMax-H3",
      railName: "MiniMax-H3",
      tag: "有声视频",
      theme: "violet",
      icon: ICONS.video,
      repo: "Comfy-Org/MiniMax-H3",
      summary: "文生或首尾帧图生视频，同步合成原生双声道音频，内置 4 步 Turbo LoRA。",
      emptyHint: "填写提示词后提交任务，后台渲染完成将自动展示带原生音轨的视频播放器。",
      endpoint: "/api/v1/minimax-h3/generations",
      actionLabel: "生成有声视频",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "202 异步任务",
      reqParams: [
        ["prompt", "string", "必填", "画面动作与声音描述（1..4000 字符）"],
        ["width / height", "int", "864 / 480", "256..1920 px，自动向下对齐 32 倍数"],
        ["duration_sec", "float", "5.0", "0.5..30.0 秒，未指定 frame_length 时生效"],
        ["frame_length", "int?", "null", "5..720 帧，自动向上对齐 17k+5 网格"],
        ["fps", "float", "24.0", "8..60 帧率"],
        ["first_frame", "url|b64|file", "null", "首帧锚点图（multipart 字段 first_frame_file）"],
        ["last_frame", "url|b64|file", "null", "尾帧插值图（multipart 字段 last_frame_file）"],
        ["use_turbo_lora", "bool", "true", "启用 4 步加速 LoRA"],
        ["lora_strength", "float", "1.0", "0.0..1.5，Turbo LoRA 权重强度"],
        ["steps", "int?", "auto (4/20)", "1..100，留空自动按 Turbo 状态决定"],
        ["sampler_name", "enum", "res_multistep", "13 种 ComfyUI 采样器"],
        ["scheduler", "enum", "simple", "9 种噪声调度器"],
        ["denoise", "float", "1.0", "0.05..1.0 去噪强度"],
        ["seed", "int?", "random", "0..2^48-1 随机种子"],
        ["enable_audio", "bool", "true", "是否解码并封装原生双声道音频"],
        ["output_format", "enum", "mp4", "输出容器：mp4 | webm"],
      ],
      respParams: [
        ["task_id", "string", "异步任务唯一标识"],
        ["status", "enum", "queued | running | succeeded | failed"],
        ["result.url", "string", "鉴权视频直链（支持浏览器流式播放）"],
        ["result.frame_length", "int", "对齐后的实际生成帧数"],
        ["result.seed", "int", "本次渲染使用的随机种子"],
      ],
    },
    flux3_klein: {
      id: "flux3_klein",
      shortName: "FLUX.3 Klein",
      railName: "FLUX.3",
      tag: "生图编辑",
      theme: "fuchsia",
      icon: ICONS.image,
      repo: "black-forest-labs/flux-3-image-klein",
      summary: "16 步蒸馏高清文生图，支持最多 10 张参考图融合编辑与 0~1000 布局框控制。",
      emptyHint: "生成结果支持多图浏览、原图下载及一键送入 MiniMax-H3 作为首帧。",
      endpoint: "/api/v1/flux3-klein/generations",
      actionLabel: "生成图像",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "200 同步 / 202 异步",
      reqParams: [
        ["prompt", "string", "必填", "图像描述或编辑指令，可引用 <ref_image_i>"],
        ["reference_images", "array", "[]", "0..10 张参考图（URL/Base64 或 reference_files）"],
        ["layout_boxes", "array?", "null", "0..1000 坐标框 [{id, bbox:[y1,x1,y2,x2], desc}]"],
        ["width / height", "int", "1024 / 1024", "256..2048 px，自动向下对齐 16 倍数"],
        ["num_inference_steps", "int", "16", "1..50 蒸馏推理步数"],
        ["num_images", "int", "1", "1..4 连续出图数量（seed 递增）"],
        ["seed", "int?", "random", "0..2^31-1 基础随机种子"],
        ["output_format", "enum", "png", "png | webp | jpeg"],
        ["output_quality", "int", "95", "1..100 编码质量"],
        ["sync", "bool", "false", "true 同步等待 / false 异步排队"],
      ],
      respParams: [
        ["images[]", "array", "图像列表（url / filename / seed / width / height）"],
        ["effective_prompt", "string", "拼接布局标注后的最终推理提示词"],
        ["elapsed_sec", "float", "推理总耗时（秒）"],
      ],
    },
    hy_mt3: {
      id: "hy_mt3",
      shortName: "Hy-MT3-7B",
      railName: "Hy-MT3",
      tag: "多语精翻",
      theme: "sky",
      icon: ICONS.translate,
      repo: "tencent/Hy-MT3-7B",
      summary: "腾讯混元 102 语种工业级翻译，支持字幕批量微批翻译、术语表锁定与上下文参考。",
      emptyHint: "输入单段或批量多行原文开始翻译，译文支持一键复制。",
      endpoint: "/api/v1/hy-mt3/translations",
      actionLabel: "立即翻译",
      contentTypeHint: "application/json",
      respModeHint: "200 同步 / 202 异步",
      reqParams: [
        ["text", "string?", "null", "单条待译文本（与 texts 二选一）"],
        ["texts", "string[]?", "null", "批量数组（≤200 条，自动跳过空行）"],
        ["source_lang", "string?", "null", "源语种全称，留空由模型自动识别"],
        ["target_lang", "string", "Chinese", "目标语种全称（支持 102 语种）"],
        ["glossary", "object?", "null", "术语干预字典 {原术语: 指定译法}"],
        ["context", "string?", "null", "背景信息或前文语境参考"],
        ["temperature", "float", "0.2", "0.0..2.0（设为 0 启用确定性贪婪解码）"],
        ["top_p", "float", "0.6", "0.01..1.0 核采样阈值"],
        ["top_k", "int", "20", "0..100（0 表示不限制）"],
        ["repetition_penalty", "float", "1.05", "1.0..2.0 重复惩罚"],
        ["max_new_tokens", "int", "1024", "16..8192 单条最大输出长度"],
        ["sync", "bool", "true", "大批量建议设为 false 走异步任务"],
      ],
      respParams: [
        ["translated_text", "string?", "单条模式下的译文结果"],
        ["translations", "string[]", "全部译文数组（与输入严格一一对应）"],
        ["count", "int", "翻译条数"],
        ["elapsed_sec", "float", "推理耗时（秒）"],
      ],
    },
    qwen3_asr: {
      id: "qwen3_asr",
      shortName: "Qwen3-ASR",
      railName: "Qwen-ASR",
      tag: "语音识别",
      theme: "emerald",
      icon: ICONS.asr,
      repo: "Qwen/Qwen3-ASR-1.7B",
      summary: "支持 30 种语言与 22 种中文方言高精度转写，可选串联时间轴并直接导出 SRT/VTT。",
      emptyHint: "上传音频或视频文件开始识别，结果支持一键导出字幕或送入 Hy-MT3 翻译。",
      endpoint: "/api/v1/qwen3-asr/transcriptions",
      actionLabel: "开始语音识别",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "json | text | srt | vtt",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "音频或视频文件（视频自动提取 16kHz 音轨）"],
        ["language", "enum", "auto", "auto + 30 核心语言 + 22 中文方言"],
        ["with_timestamps", "bool", "false", "串联 Qwen3-ForcedAligner 输出毫秒级时间戳"],
        ["max_new_tokens", "int", "1024", "64..8192 单段最大解码 Token"],
        ["max_inference_batch_size", "int", "32", "1..128 推理微批上限"],
        ["response_format", "enum", "json", "json | text | srt | vtt（字幕格式自动开对齐）"],
        ["sync", "bool", "true", "长音频建议设为 false 走异步"],
      ],
      respParams: [
        ["language", "string", "检出的实际语种"],
        ["text", "string", "完整转写文本"],
        ["timestamps[]", "array", "词/字级时间戳 [{text, start_time, end_time}]"],
        ["srt / vtt", "string?", "自动断句后的标准字幕文本"],
      ],
    },
    qwen3_aligner: {
      id: "qwen3_aligner",
      shortName: "Qwen3-Aligner",
      railName: "Aligner",
      tag: "时间轴对齐",
      theme: "teal",
      icon: ICONS.align,
      repo: "Qwen/Qwen3-ForcedAligner-0.6B",
      summary: "针对已知台词或歌词执行毫秒级音文强制对齐，严格保持原词不重跑 ASR。",
      emptyHint: "提供音频与对应的准确文本，即可生成词级/字级时间轴及 SRT / VTT 字幕。",
      endpoint: "/api/v1/qwen3-aligner/alignments",
      actionLabel: "执行强制对齐",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "json | srt | vtt",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "音频或视频文件（URL / Base64 / 上传）"],
        ["text", "string", "必填", "已知台词或歌词原文（不会改写原词）"],
        ["language", "enum", "Chinese", "严格校验官方 11 种对齐支持语言"],
        ["granularity", "enum", "word", "word（原生词/字单元）| char（强制字级细分）"],
        ["response_format", "enum", "json", "json | srt | vtt"],
        ["sync", "bool", "true", "同步或异步执行"],
      ],
      respParams: [
        ["alignments[]", "array", "精确时间轴 [{text, start_time, end_time}]"],
        ["segments[]", "array", "字幕断句片段数组"],
        ["srt / vtt", "string", "可直接导入剪辑软件的标准字幕"],
      ],
    },
    bs_roformer: {
      id: "bs_roformer",
      shortName: "BS-RoFormer",
      railName: "RoFormer",
      tag: "人声分离",
      theme: "amber",
      icon: ICONS.separate,
      repo: "BS-RoFormer Viperx-1297",
      summary: "SDR 12.98 榜首人声与伴奏分离，支持多格式导出、单轨提取与完整 MDXC 推理调优。",
      emptyHint: "上传歌曲或视频音轨，分离完成后将生成纯人声与纯伴奏在线试听播放器。",
      endpoint: "/api/v1/bs-roformer/separations",
      actionLabel: "开始音轨分离",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "200 同步 / 202 异步",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "音视频输入（URL / Base64 / 上传）"],
        ["output_format", "enum", "wav", "输出格式：wav | flac | mp3 | m4a"],
        ["bitrate", "string", "320k", "有损格式（mp3 / m4a）目标比特率"],
        ["sample_rate", "int", "44100", "8000..192000 Hz 输出采样率"],
        ["output_single_stem", "enum?", "null", "null 双轨全出 | Vocals | Instrumental"],
        ["normalization_threshold", "float", "0.9", "0.1..1.0 峰值归一化阈值"],
        ["amplification_threshold", "float", "0.0", "0.0..1.0 低音量放大阈值（0 关闭）"],
        ["invert_using_spec", "bool", "false", "启用频谱反相算法提取副轨"],
        ["mdxc_params", "object", "见高级参数", "segment_size / overlap / batch_size / pitch_shift"],
        ["sync", "bool", "false", "长音频默认 false 走异步任务"],
      ],
      respParams: [
        ["stems[]", "array", "音轨数组 [{stem, filename, url, format}]"],
        ["sample_rate", "int", "输出采样率（Hz）"],
        ["elapsed_sec", "float", "分离耗时（秒）"],
      ],
    },
  };

  function toPyLiteral(val, indent = 0) {
    const pad = "  ".repeat(indent);
    const padIn = "  ".repeat(indent + 1);
    if (val === null || val === undefined) return "None";
    if (typeof val === "boolean") return val ? "True" : "False";
    if (typeof val === "number") return String(val);
    if (typeof val === "string") return JSON.stringify(val);
    if (Array.isArray(val)) {
      if (val.length === 0) return "[]";
      const items = val.map((v) => `${padIn}${toPyLiteral(v, indent + 1)}`);
      return `[\n${items.join(",\n")}\n${pad}]`;
    }
    if (typeof val === "object") {
      const entries = Object.entries(val).filter(([, v]) => v !== undefined);
      if (entries.length === 0) return "{}";
      const lines = entries.map(
        ([k, v]) => `${padIn}${JSON.stringify(k)}: ${toPyLiteral(v, indent + 1)}`
      );
      return `{\n${lines.join(",\n")}\n${pad}}`;
    }
    return JSON.stringify(val);
  }

  function escapeShellSingle(str) {
    return String(str).replace(/'/g, `'\\''`);
  }

  function generateSnippet({ modelId, origin, apiKey, lang, payload, files, isAsync }) {
    const spec = MODELS[modelId];
    const url = `${origin}${spec.endpoint}`;
    const key = apiKey || "YOUR_API_KEY";
    const hasFiles = files && files.length > 0;

    if (lang === "curl") {
      if (hasFiles) {
        const lines = [
          `curl -X POST '${url}' \\`,
          `  -H 'X-API-Key: ${escapeShellSingle(key)}' \\`,
        ];
        files.forEach((f) => {
          lines.push(`  -F '${f.field}=@${f.filename || "sample.bin"}' \\`);
        });
        Object.entries(payload).forEach(([k, v]) => {
          if (v === undefined || v === null || v === "") return;
          const valStr = typeof v === "object" ? JSON.stringify(v) : String(v);
          lines.push(`  -F '${k}=${escapeShellSingle(valStr)}' \\`);
        });
        lines[lines.length - 1] = lines[lines.length - 1].replace(/ \\$/, "");
        if (isAsync) {
          lines.push("");
          lines.push(`# 轮询任务状态`);
          lines.push(`curl '${origin}/api/v1/tasks/<TASK_ID>' -H 'X-API-Key: ${escapeShellSingle(key)}'`);
        }
        return lines.join("\n");
      }

      const jsonBody = JSON.stringify(payload, null, 2);
      const out = [
        `curl -X POST '${url}' \\`,
        `  -H 'Content-Type: application/json' \\`,
        `  -H 'X-API-Key: ${escapeShellSingle(key)}' \\`,
        `  -d '${escapeShellSingle(jsonBody)}'`,
      ];
      if (isAsync) {
        out.push("");
        out.push(`# 轮询任务状态`);
        out.push(`curl '${origin}/api/v1/tasks/<TASK_ID>' -H 'X-API-Key: ${escapeShellSingle(key)}'`);
      }
      return out.join("\n");
    }

    if (lang === "python") {
      const lines = ["import time", "import requests", ""];
      lines.push(`BASE_URL = ${JSON.stringify(origin)}`);
      lines.push(`HEADERS = {"X-API-Key": ${JSON.stringify(key)}}`);
      lines.push("");

      if (hasFiles) {
        const filePairs = files
          .map((f) => `    (${JSON.stringify(f.field)}, open(${JSON.stringify(f.filename || "sample.bin")}, "rb"))`)
          .join(",\n");
        const dataMap = {};
        Object.entries(payload).forEach(([k, v]) => {
          if (v === undefined || v === null || v === "") return;
          dataMap[k] = typeof v === "object" ? JSON.stringify(v) : String(v);
        });
        lines.push(`files = [\n${filePairs}\n]`);
        lines.push(`data = ${toPyLiteral(dataMap)}`);
        lines.push(`resp = requests.post(f"{BASE_URL}${spec.endpoint}", headers=HEADERS, files=files, data=data)`);
      } else {
        lines.push(`payload = ${toPyLiteral(payload)}`);
        lines.push(`resp = requests.post(f"{BASE_URL}${spec.endpoint}", headers=HEADERS, json=payload)`);
      }
      lines.push("resp.raise_for_status()");

      const rawTextFmt =
        (modelId === "qwen3_asr" || modelId === "qwen3_aligner") &&
        payload.response_format &&
        payload.response_format !== "json" &&
        !isAsync;

      if (rawTextFmt) {
        lines.push("print(resp.text)");
      } else if (isAsync) {
        lines.push("task = resp.json()");
        lines.push('task_id = task["task_id"]');
        lines.push("");
        lines.push("while True:");
        lines.push('    poll = requests.get(f"{BASE_URL}/api/v1/tasks/{task_id}", headers=HEADERS).json()');
        lines.push('    if poll["status"] in ("succeeded", "failed"):');
        lines.push("        print(poll)");
        lines.push("        break");
        lines.push("    time.sleep(2)");
      } else {
        lines.push("print(resp.json())");
      }
      return lines.join("\n");
    }

    const lines = [
      `const BASE_URL = ${JSON.stringify(origin)};`,
      `const API_KEY = ${JSON.stringify(key)};`,
      "",
    ];
    if (hasFiles) {
      lines.push("const form = new FormData();");
      files.forEach((f) => {
        lines.push(`form.append(${JSON.stringify(f.field)}, fileBlob, ${JSON.stringify(f.filename || "sample.bin")});`);
      });
      Object.entries(payload).forEach(([k, v]) => {
        if (v === undefined || v === null || v === "") return;
        const valStr = typeof v === "object" ? JSON.stringify(v) : String(v);
        lines.push(`form.append(${JSON.stringify(k)}, ${JSON.stringify(valStr)});`);
      });
      lines.push("");
      lines.push(`const res = await fetch(\`\${BASE_URL}${spec.endpoint}\`, {`);
      lines.push('  method: "POST",');
      lines.push('  headers: { "X-API-Key": API_KEY },');
      lines.push("  body: form,");
      lines.push("});");
    } else {
      lines.push(`const payload = ${JSON.stringify(payload, null, 2)};`);
      lines.push("");
      lines.push(`const res = await fetch(\`\${BASE_URL}${spec.endpoint}\`, {`);
      lines.push('  method: "POST",');
      lines.push('  headers: { "Content-Type": "application/json", "X-API-Key": API_KEY },');
      lines.push("  body: JSON.stringify(payload),");
      lines.push("});");
    }

    const rawTextFmt =
      (modelId === "qwen3_asr" || modelId === "qwen3_aligner") &&
      payload.response_format &&
      payload.response_format !== "json" &&
      !isAsync;

    if (rawTextFmt) {
      lines.push("console.log(await res.text());");
    } else if (isAsync) {
      lines.push("const { task_id } = await res.json();");
      lines.push("");
      lines.push("for (;;) {");
      lines.push("  const poll = await fetch(`${BASE_URL}/api/v1/tasks/${task_id}`, {");
      lines.push('    headers: { "X-API-Key": API_KEY },');
      lines.push("  }).then((r) => r.json());");
      lines.push('  if (poll.status === "succeeded" || poll.status === "failed") {');
      lines.push("    console.log(poll);");
      lines.push("    break;");
      lines.push("  }");
      lines.push("  await new Promise((r) => setTimeout(r, 2000));");
      lines.push("}");
    } else {
      lines.push("console.log(await res.json());");
    }
    return lines.join("\n");
  }

  return {
    MODELS,
    MODEL_ORDER: [
      "minimax_h3",
      "flux3_klein",
      "hy_mt3",
      "qwen3_asr",
      "qwen3_aligner",
      "bs_roformer",
    ],
    MINIMAX_SAMPLERS,
    MINIMAX_SCHEDULERS,
    QWEN3_ASR_CORE_LANGS,
    QWEN3_ASR_DIALECTS,
    QWEN3_ALIGNER_LANGS,
    HY_MT3_LANGS,
    generateSnippet,
  };
})();

/* 模型官方原始厂商 Logo、元数据参数表与 cURL / Python / TypeScript 实时联动代码生成器 */

window.GATEWAY_SPECS = (() => {
  const MINIMAX_SAMPLERS = [
    "res_multistep", "euler", "euler_ancestral", "dpmpp_2m", "dpmpp_2m_sde",
    "dpmpp_sde", "dpmpp_3m_sde", "heun", "heunpp2", "uni_pc", "uni_pc_bh2", "lcm", "ddim",
  ];

  const MINIMAX_SCHEDULERS = [
    "simple", "beta", "normal", "karras", "exponential",
    "sgm_uniform", "ddim_uniform", "linear_quadratic", "kl_optimal",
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

  const MODELS = {
    minimax_h3: {
      id: "minimax_h3",
      shortName: "MiniMax-H3",
      railName: "MiniMax",
      vendor: "MiniMax · Comfy-Org",
      tag: "有声视频",
      logo: "/assets/logos/minimax.svg",
      repo: "Comfy-Org/MiniMax-H3",
      summary: "文生视频、首帧图生视频与首尾帧过渡生视频，同步合成原生双声道音频。",
      emptyHint: "不传图为文生视频，传首帧为图生视频，同时传首尾帧可做起止过渡（fl2va 模型原生支持）。",
      starters: [
        ["雨夜霓虹超跑", "A cinematic tracking shot of a silver sports car speeding through a neon rain-soaked street at night. Audio: deep engine roar, rain pattering, distant thunder."],
        ["海边灯塔航拍", "Slow aerial drone shot orbiting a white coastal lighthouse at golden sunset, waves crashing against basalt cliffs. Audio: ocean surf and gentle sea breeze."],
        ["咖啡馆清晨微距", "Warm macro shot of freshly roasted espresso pouring into a ceramic cup on a wooden table by a rainy window. Audio: soft coffee pour, gentle rain outside."],
      ],
      endpoint: "/api/v1/minimax-h3/generations",
      actionLabel: "生成视频",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "202 异步任务",
      reqParams: [
        ["prompt", "string", "必填", "画面动作与声音描述（1..4000 字符）"],
        ["width / height", "int", "864 / 480", "256..1920 px，自动对齐 32 倍数"],
        ["duration_sec", "float", "5.0", "0.5..30.0 秒，未指定 frame_length 时生效"],
        ["frame_length", "int?", "null", "5..720 帧，自动对齐 17k+5 时间网格"],
        ["fps", "float", "24.0", "8..60 输出帧率"],
        ["first_frame", "url|b64|file", "null", "首帧锚点图（multipart 字段 first_frame_file）"],
        ["last_frame", "url|b64|file", "null", "尾帧插值图（multipart 字段 last_frame_file）"],
        ["use_turbo_lora", "bool", "true", "启用 4 步加速 Turbo LoRA"],
        ["lora_strength", "float", "1.0", "0.0..1.5 LoRA 强度"],
        ["steps", "int?", "auto (4/20)", "1..100 采样步数"],
        ["sampler_name", "enum", "res_multistep", "13 种 ComfyUI 采样器"],
        ["scheduler", "enum", "simple", "9 种噪声调度器"],
        ["denoise", "float", "1.0", "0.05..1.0 去噪强度"],
        ["seed", "int?", "random", "0..2^48-1 随机种子"],
        ["enable_audio", "bool", "true", "是否解码并封装原生双声道音频"],
        ["output_format", "enum", "mp4", "mp4 | webm"],
      ],
      respParams: [
        ["task_id", "string", "异步任务唯一 ID"],
        ["status", "enum", "queued | running | succeeded | failed"],
        ["result.url", "string", "鉴权视频直链（支持流式播放与下载）"],
        ["result.frame_length", "int", "对齐后的实际生成帧数"],
        ["result.seed", "int", "本次渲染随机种子"],
      ],
    },
    flux3_klein: {
      id: "flux3_klein",
      shortName: "FLUX.3 Klein",
      railName: "FLUX.3",
      vendor: "Black Forest Labs",
      tag: "生图编辑",
      logo: "/assets/logos/flux.svg",
      repo: "black-forest-labs/flux-3-image-klein",
      summary: "16 步蒸馏高清生图，支持最多 10 张参考图融合编辑与 0~1000 布局框。",
      emptyHint: "在下方输入画面描述或编辑指令，支持拖入参考图并在右侧精调参数。",
      starters: [
        ["雨夜电影人像", "Editorial portrait of a detective under a translucent umbrella on a rain-slicked neon alley at night, 85mm lens, crisp natural skin texture."],
        ["极简静物棚拍", "Minimalist studio product photography of a frosted glass perfume bottle resting on travertine stone, soft architectural sunlight shadows, clean neutral background."],
        ["浮空岛屿概念画", "Breathtaking wide-angle concept art of a tranquil floating terraced garden above golden clouds at dawn, delicate waterfalls, ultra detailed."],
      ],
      endpoint: "/api/v1/flux3-klein/generations",
      actionLabel: "生成图像",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "200 同步 / 202 异步",
      reqParams: [
        ["prompt", "string", "必填", "图像描述或编辑指令，可引用 <ref_image_0>..<ref_image_9>"],
        ["reference_images", "array", "[]", "0..10 张参考图（URL / Base64 或 reference_files）"],
        ["layout_boxes", "array?", "null", "0..1000 坐标框 [{id, bbox:[y1,x1,y2,x2], desc}]"],
        ["width / height", "int", "1024 / 1024", "256..2048 px，自动对齐 16 倍数"],
        ["num_inference_steps", "int", "16", "1..50 推理步数"],
        ["num_images", "int", "1", "1..4 生成张数（seed 递增）"],
        ["seed", "int?", "random", "0..2^31-1 基础随机种子"],
        ["output_format", "enum", "png", "png | webp | jpeg"],
        ["output_quality", "int", "95", "1..100 编码质量"],
        ["sync", "bool", "false", "true 同步等待 / false 异步排队"],
      ],
      respParams: [
        ["images[]", "array", "图像数组（url / filename / seed / width / height）"],
        ["effective_prompt", "string", "拼接布局标注后的最终推理提示词"],
        ["elapsed_sec", "float", "推理总耗时（秒）"],
      ],
    },
    hy_mt3: {
      id: "hy_mt3",
      shortName: "Hy-MT3-7B",
      railName: "Hy-MT3",
      vendor: "Tencent Hunyuan",
      tag: "多语精翻",
      logo: "/assets/logos/hunyuan.svg",
      repo: "tencent/Hy-MT3-7B",
      summary: "102 语种高质量工业翻译，支持字幕批量翻译、术语表锁定与上下文参考。",
      emptyHint: "在下方输入单段或批量多行原文，右侧可切换目标语种与术语锁定。",
      starters: [
        ["技术架构描述", "All six multimodal models are deployed behind a unified GPU gateway with automatic VRAM scheduling and zero-downtime hot residency."],
        ["影视对白示例", "The fog never really lifts over this harbor, but if you wait until dawn, the lighthouse always brings the ships home."],
      ],
      endpoint: "/api/v1/hy-mt3/translations",
      actionLabel: "开始翻译",
      contentTypeHint: "application/json",
      respModeHint: "200 同步 / 202 异步",
      reqParams: [
        ["text", "string?", "null", "单条待译文本（与 texts 二选一）"],
        ["texts", "string[]?", "null", "批量数组（≤200 条，空行自动保留）"],
        ["source_lang", "string?", "null", "源语种全称，留空由模型自动检测"],
        ["target_lang", "string", "Chinese", "目标语种全称"],
        ["glossary", "object?", "null", "术语干预字典 {原术语: 指定译法}"],
        ["context", "string?", "null", "背景信息或前文语境参考"],
        ["temperature", "float", "0.2", "0.0..2.0（0 启用确定性贪婪解码）"],
        ["top_p", "float", "0.6", "0.01..1.0 核采样概率阈值"],
        ["top_k", "int", "20", "0..100（0 表示不限）"],
        ["repetition_penalty", "float", "1.05", "1.0..2.0 重复惩罚"],
        ["max_new_tokens", "int", "1024", "16..8192 单条最大输出 Token"],
        ["sync", "bool", "true", "大批量建议关闭走异步任务"],
      ],
      respParams: [
        ["translated_text", "string?", "单条模式译文"],
        ["translations", "string[]", "全部译文数组（与输入一一对应）"],
        ["count", "int", "翻译条数"],
        ["elapsed_sec", "float", "推理耗时（秒）"],
      ],
    },
    qwen3_asr: {
      id: "qwen3_asr",
      shortName: "Qwen3-ASR",
      railName: "Qwen ASR",
      vendor: "Alibaba Qwen",
      tag: "语音识别",
      logo: "/assets/logos/qwen.svg",
      repo: "Qwen/Qwen3-ASR-1.7B",
      summary: "支持 30 种语言与 22 种中文方言高精度转写，支持时间戳与 SRT / VTT 导出。",
      emptyHint: "在下方上传音频/视频或填入直链开始转写，结果可直接导出字幕或送入翻译。",
      endpoint: "/api/v1/qwen3-asr/transcriptions",
      actionLabel: "开始识别",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "json | text | srt | vtt",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "音频或视频文件（视频自动抽取 16kHz 音轨）"],
        ["language", "enum", "auto", "auto + 30 核心语言 + 22 中文方言"],
        ["with_timestamps", "bool", "false", "串联 ForcedAligner 输出逐词时间戳"],
        ["max_new_tokens", "int", "1024", "64..8192 单段最大解码 Token"],
        ["max_inference_batch_size", "int", "32", "1..128 推理微批上限"],
        ["response_format", "enum", "json", "json | text | srt | vtt"],
        ["sync", "bool", "true", "长音频建议关闭走异步"],
      ],
      respParams: [
        ["language", "string", "实际检出语种"],
        ["text", "string", "完整转写文本"],
        ["timestamps[]", "array", "词/字级时间戳 [{text, start_time, end_time}]"],
        ["srt / vtt", "string?", "自动断句后的标准字幕文本"],
      ],
    },
    qwen3_aligner: {
      id: "qwen3_aligner",
      shortName: "Qwen3-Aligner",
      railName: "Aligner",
      vendor: "Alibaba Qwen",
      tag: "强制对齐",
      logo: "/assets/logos/qwen.svg",
      repo: "Qwen/Qwen3-ForcedAligner-0.6B",
      summary: "针对已知台词或歌词进行毫秒级音文强制对齐，严守原词不重跑 ASR。",
      emptyHint: "在下方提供音频与对应的已知文本，即可产出词级或字级精确时间轴。",
      endpoint: "/api/v1/qwen3-aligner/alignments",
      actionLabel: "开始对齐",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "json | srt | vtt",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "音频或视频文件（URL / Base64 / 上传）"],
        ["text", "string", "必填", "已知台词或歌词原文（严格不改写原词）"],
        ["language", "enum", "Chinese", "严格支持官方 11 种对齐语言"],
        ["granularity", "enum", "word", "word（原生词/字单元）| char（强制字级细分）"],
        ["response_format", "enum", "json", "json | srt | vtt"],
        ["sync", "bool", "true", "同步或异步执行"],
      ],
      respParams: [
        ["alignments[]", "array", "精确时间轴 [{text, start_time, end_time}]"],
        ["segments[]", "array", "自动断句后的字幕片段"],
        ["srt / vtt", "string", "标准字幕文件内容"],
      ],
    },
    bs_roformer: {
      id: "bs_roformer",
      shortName: "BS-RoFormer",
      railName: "RoFormer",
      vendor: "ByteDance · UVR",
      tag: "人声分离",
      logo: "/assets/logos/bytedance.svg",
      repo: "BS-RoFormer Viperx-1297",
      summary: "SDR 12.98 高精度人声与立体声伴奏分离，支持多格式与 MDXC 底层精调。",
      emptyHint: "在下方上传歌曲或视频音轨，分离后将展示纯人声与纯伴奏试听播放器。",
      endpoint: "/api/v1/bs-roformer/separations",
      actionLabel: "分离音轨",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "200 同步 / 202 异步",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "音频或视频输入（URL / Base64 / 上传）"],
        ["output_format", "enum", "wav", "wav | flac | mp3 | m4a"],
        ["bitrate", "string", "320k", "有损格式（mp3 / m4a）比特率"],
        ["sample_rate", "int", "44100", "8000..192000 Hz 输出采样率"],
        ["output_single_stem", "enum?", "null", "null 双轨 | Vocals | Instrumental"],
        ["normalization_threshold", "float", "0.9", "0.1..1.0 峰值归一化阈值"],
        ["amplification_threshold", "float", "0.0", "0.0..1.0 低音量放大阈值"],
        ["invert_using_spec", "bool", "false", "启用频谱反相方式计算副轨"],
        ["mdxc_params", "object", "见右侧高级", "segment_size / overlap / batch_size / pitch_shift"],
        ["sync", "bool", "false", "长音频默认关闭走异步队列"],
      ],
      respParams: [
        ["stems[]", "array", "分离音轨列表 [{stem, filename, url, format}]"],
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
      return `[\n${val.map((v) => `${padIn}${toPyLiteral(v, indent + 1)}`).join(",\n")}\n${pad}]`;
    }
    if (typeof val === "object") {
      const entries = Object.entries(val).filter(([, v]) => v !== undefined);
      if (entries.length === 0) return "{}";
      return `{\n${entries.map(([k, v]) => `${padIn}${JSON.stringify(k)}: ${toPyLiteral(v, indent + 1)}`).join(",\n")}\n${pad}}`;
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
        files.forEach((f) => lines.push(`  -F '${f.field}=@${f.filename || "sample.bin"}' \\`));
        Object.entries(payload).forEach(([k, v]) => {
          if (v === undefined || v === null || v === "") return;
          const valStr = typeof v === "object" ? JSON.stringify(v) : String(v);
          lines.push(`  -F '${k}=${escapeShellSingle(valStr)}' \\`);
        });
        lines[lines.length - 1] = lines[lines.length - 1].replace(/ \\$/, "");
        if (isAsync) {
          lines.push("", "# 轮询任务状态", `curl '${origin}/api/v1/tasks/<TASK_ID>' -H 'X-API-Key: ${escapeShellSingle(key)}'`);
        }
        return lines.join("\n");
      }

      const out = [
        `curl -X POST '${url}' \\`,
        `  -H 'Content-Type: application/json' \\`,
        `  -H 'X-API-Key: ${escapeShellSingle(key)}' \\`,
        `  -d '${escapeShellSingle(JSON.stringify(payload, null, 2))}'`,
      ];
      if (isAsync) {
        out.push("", "# 轮询任务状态", `curl '${origin}/api/v1/tasks/<TASK_ID>' -H 'X-API-Key: ${escapeShellSingle(key)}'`);
      }
      return out.join("\n");
    }

    if (lang === "python") {
      const lines = ["import time", "import requests", "", `BASE_URL = ${JSON.stringify(origin)}`, `HEADERS = {"X-API-Key": ${JSON.stringify(key)}}`, ""];
      if (hasFiles) {
        const filePairs = files
          .map((f) => `    (${JSON.stringify(f.field)}, open(${JSON.stringify(f.filename || "sample.bin")}, "rb"))`)
          .join(",\n");
        const dataMap = {};
        Object.entries(payload).forEach(([k, v]) => {
          if (v === undefined || v === null || v === "") return;
          dataMap[k] = typeof v === "object" ? JSON.stringify(v) : String(v);
        });
        lines.push(`files = [\n${filePairs}\n]`, `data = ${toPyLiteral(dataMap)}`, `resp = requests.post(f"{BASE_URL}${spec.endpoint}", headers=HEADERS, files=files, data=data)`);
      } else {
        lines.push(`payload = ${toPyLiteral(payload)}`, `resp = requests.post(f"{BASE_URL}${spec.endpoint}", headers=HEADERS, json=payload)`);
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
        lines.push("task = resp.json()", 'task_id = task["task_id"]', "", "while True:", '    poll = requests.get(f"{BASE_URL}/api/v1/tasks/{task_id}", headers=HEADERS).json()', '    if poll["status"] in ("succeeded", "failed"):', "        print(poll)", "        break", "    time.sleep(2)");
      } else {
        lines.push("print(resp.json())");
      }
      return lines.join("\n");
    }

    const lines = [`const BASE_URL = ${JSON.stringify(origin)};`, `const API_KEY = ${JSON.stringify(key)};`, ""];
    if (hasFiles) {
      lines.push("const form = new FormData();");
      files.forEach((f) => lines.push(`form.append(${JSON.stringify(f.field)}, fileBlob, ${JSON.stringify(f.filename || "sample.bin")});`));
      Object.entries(payload).forEach(([k, v]) => {
        if (v === undefined || v === null || v === "") return;
        const valStr = typeof v === "object" ? JSON.stringify(v) : String(v);
        lines.push(`form.append(${JSON.stringify(k)}, ${JSON.stringify(valStr)});`);
      });
      lines.push("", `const res = await fetch(\`\${BASE_URL}${spec.endpoint}\`, {`, '  method: "POST",', '  headers: { "X-API-Key": API_KEY },', "  body: form,", "});");
    } else {
      lines.push(`const payload = ${JSON.stringify(payload, null, 2)};`, "", `const res = await fetch(\`\${BASE_URL}${spec.endpoint}\`, {`, '  method: "POST",', '  headers: { "Content-Type": "application/json", "X-API-Key": API_KEY },', "  body: JSON.stringify(payload),", "});");
    }

    const rawTextFmt =
      (modelId === "qwen3_asr" || modelId === "qwen3_aligner") &&
      payload.response_format &&
      payload.response_format !== "json" &&
      !isAsync;

    if (rawTextFmt) {
      lines.push("console.log(await res.text());");
    } else if (isAsync) {
      lines.push("const { task_id } = await res.json();", "", "for (;;) {", "  const poll = await fetch(`${BASE_URL}/api/v1/tasks/${task_id}`, {", '    headers: { "X-API-Key": API_KEY },', "  }).then((r) => r.json());", '  if (poll.status === "succeeded" || poll.status === "failed") {', "    console.log(poll);", "    break;", "  }", "  await new Promise((r) => setTimeout(r, 2000));", "}");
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

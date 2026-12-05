/* 模型元数据、完整底层参数枚举与 cURL / Python / TypeScript 实时联动代码生成器 */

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

  const MODELS = {
    minimax_h3: {
      id: "minimax_h3",
      shortName: "MiniMax-H3",
      tag: "视频",
      repo: "Comfy-Org/MiniMax-H3",
      endpoint: "/api/v1/minimax-h3/generations",
      actionLabel: "生成视频",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "202 Async Task",
      reqParams: [
        ["prompt", "string", "必填", "1..4000 chars"],
        ["width / height", "int", "864 / 480", "256..1920，对齐 32"],
        ["duration_sec", "float", "5.0", "0.5..30.0 s"],
        ["frame_length", "int?", "null", "5..720，对齐 17k+5"],
        ["fps", "float", "24.0", "8..60"],
        ["first_frame", "url|b64|file", "null", "first_frame_file"],
        ["last_frame", "url|b64|file", "null", "last_frame_file"],
        ["use_turbo_lora", "bool", "true", "4步加速 LoRA"],
        ["lora_strength", "float", "1.0", "0.0..1.5"],
        ["steps", "int?", "auto (4/20)", "1..100"],
        ["sampler_name", "enum", "res_multistep", "13 种采样器"],
        ["scheduler", "enum", "simple", "9 种调度器"],
        ["denoise", "float", "1.0", "0.05..1.0"],
        ["seed", "int?", "random", "0..2^48-1"],
        ["enable_audio", "bool", "true", "双声道原生音频"],
        ["output_format", "enum", "mp4", "mp4 | webm"],
      ],
      respParams: [
        ["task_id", "string", "异步任务 ID"],
        ["status", "enum", "queued | running | succeeded | failed"],
        ["result.url", "string", "鉴权视频下载直链"],
        ["result.frame_length", "int", "实际对齐帧数"],
        ["result.seed", "int", "本次渲染随机种子"],
      ],
    },
    flux3_klein: {
      id: "flux3_klein",
      shortName: "FLUX.3 Klein",
      tag: "图像",
      repo: "black-forest-labs/flux-3-image-klein",
      endpoint: "/api/v1/flux3-klein/generations",
      actionLabel: "生成图像",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "200 Sync / 202 Async",
      reqParams: [
        ["prompt", "string", "必填", "支持 <ref_image_i>"],
        ["reference_images", "array", "[]", "0..10 张 URL/B64/文件"],
        ["layout_boxes", "array?", "null", "0..1000 [y1,x1,y2,x2]"],
        ["width / height", "int", "1024 / 1024", "256..2048，对齐 16"],
        ["num_inference_steps", "int", "16", "1..50"],
        ["num_images", "int", "1", "1..4"],
        ["seed", "int?", "random", "0..2^31-1"],
        ["output_format", "enum", "png", "png | webp | jpeg"],
        ["output_quality", "int", "95", "1..100"],
        ["sync", "bool", "false", "同步或异步入队"],
      ],
      respParams: [
        ["images[]", "array", "图像数组（url / seed / width / height）"],
        ["effective_prompt", "string", "含布局标注的最终提示词"],
        ["elapsed_sec", "float", "推理耗时（秒）"],
      ],
    },
    hy_mt3: {
      id: "hy_mt3",
      shortName: "Hy-MT3-7B",
      tag: "翻译",
      repo: "tencent/Hy-MT3-7B",
      endpoint: "/api/v1/hy-mt3/translations",
      actionLabel: "执行翻译",
      contentTypeHint: "application/json",
      respModeHint: "200 Sync / 202 Async",
      reqParams: [
        ["text", "string?", "null", "单条待译文本"],
        ["texts", "string[]?", "null", "批量数组（≤200）"],
        ["source_lang", "string?", "null", "留空自动检测"],
        ["target_lang", "string", "Chinese", "目标语种全称"],
        ["glossary", "object?", "null", "{原词: 译词}"],
        ["context", "string?", "null", "背景上下文"],
        ["temperature", "float", "0.2", "0.0..2.0（0 贪婪）"],
        ["top_p", "float", "0.6", "0.01..1.0"],
        ["top_k", "int", "20", "0..100"],
        ["repetition_penalty", "float", "1.05", "1.0..2.0"],
        ["max_new_tokens", "int", "1024", "16..8192"],
        ["sync", "bool", "true", "同步或异步"],
      ],
      respParams: [
        ["translated_text", "string?", "单条模式译文"],
        ["translations", "string[]", "全部译文数组"],
        ["count", "int", "译文条数"],
        ["elapsed_sec", "float", "推理耗时（秒）"],
      ],
    },
    qwen3_asr: {
      id: "qwen3_asr",
      shortName: "Qwen3-ASR",
      tag: "识别",
      repo: "Qwen/Qwen3-ASR-1.7B",
      endpoint: "/api/v1/qwen3-asr/transcriptions",
      actionLabel: "语音识别",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "json | text | srt | vtt",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "支持 URL/B64/上传"],
        ["language", "enum", "auto", "auto + 30语言 + 22方言"],
        ["with_timestamps", "bool", "false", "串联 Aligner"],
        ["max_new_tokens", "int", "1024", "64..8192"],
        ["max_inference_batch_size", "int", "32", "1..128"],
        ["response_format", "enum", "json", "json | text | srt | vtt"],
        ["sync", "bool", "true", "同步或异步"],
      ],
      respParams: [
        ["language", "string", "检出语种"],
        ["text", "string", "完整转写文本"],
        ["timestamps[]", "array", "{text, start_time, end_time}"],
        ["srt / vtt", "string?", "字幕字符串"],
      ],
    },
    qwen3_aligner: {
      id: "qwen3_aligner",
      shortName: "Qwen3-Aligner",
      tag: "对齐",
      repo: "Qwen/Qwen3-ForcedAligner-0.6B",
      endpoint: "/api/v1/qwen3-aligner/alignments",
      actionLabel: "强制对齐",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "json | srt | vtt",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "支持 URL/B64/上传"],
        ["text", "string", "必填", "已知台词或歌词原文"],
        ["language", "enum", "Chinese", "11 种官方对齐语言"],
        ["granularity", "enum", "word", "word | char"],
        ["response_format", "enum", "json", "json | srt | vtt"],
        ["sync", "bool", "true", "同步或异步"],
      ],
      respParams: [
        ["alignments[]", "array", "{text, start_time, end_time}"],
        ["segments[]", "array", "字幕断句片段"],
        ["srt / vtt", "string", "标准字幕内容"],
      ],
    },
    bs_roformer: {
      id: "bs_roformer",
      shortName: "BS-RoFormer",
      tag: "分离",
      repo: "BS-RoFormer Viperx-1297",
      endpoint: "/api/v1/bs-roformer/separations",
      actionLabel: "分离音轨",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "200 Sync / 202 Async",
      reqParams: [
        ["audio / file", "url|b64|file", "必填", "音频或视频文件"],
        ["output_format", "enum", "wav", "wav | flac | mp3 | m4a"],
        ["bitrate", "string", "320k", "mp3 / m4a 比特率"],
        ["sample_rate", "int", "44100", "8000..192000 Hz"],
        ["output_single_stem", "enum?", "null", "null | Vocals | Instrumental"],
        ["normalization_threshold", "float", "0.9", "0.1..1.0"],
        ["amplification_threshold", "float", "0.0", "0.0..1.0"],
        ["invert_using_spec", "bool", "false", "频谱反相"],
        ["mdxc_params", "object", "见高级参数", "segment/overlap/batch/pitch"],
        ["sync", "bool", "false", "同步或异步"],
      ],
      respParams: [
        ["stems[]", "array", "{stem, filename, url, format}"],
        ["sample_rate", "int", "输出采样率"],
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

    // TypeScript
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

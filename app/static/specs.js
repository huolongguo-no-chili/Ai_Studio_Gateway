/* 模型官方原始厂商 Logo、全能力元数据、像素映射表与 cURL / Python / TypeScript 实时联动代码生成器 */

window.GATEWAY_SPECS = (() => {
  const MINIMAX_ASPECT_RATIOS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"];
  const MINIMAX_RESOLUTIONS = [
    ["480p", "480P 极速"],
    ["768p", "768P 高清"],
  ];
  const MINIMAX_RESOLUTION_MAP = {
    "16:9|480p": [864, 480],
    "9:16|480p": [480, 864],
    "1:1|480p": [640, 640],
    "4:3|480p": [736, 544],
    "3:4|480p": [544, 736],
    "21:9|480p": [1024, 448],
    "16:9|768p": [1344, 768],
    "9:16|768p": [768, 1344],
    "1:1|768p": [960, 960],
    "4:3|768p": [1024, 768],
    "3:4|768p": [768, 1024],
    "21:9|768p": [1536, 672],
  };

  const FLUX3_ASPECT_RATIOS = ["1:1", "16:9", "9:16", "4:3", "3:4", "21:9"];
  const FLUX3_RESOLUTIONS = [
    ["1K", "1K 标准"],
    ["2K", "2K 超清"],
  ];
  const FLUX3_RESOLUTION_MAP = {
    "1:1|1K": [1024, 1024],
    "16:9|1K": [1360, 768],
    "9:16|1K": [768, 1360],
    "4:3|1K": [1152, 864],
    "3:4|1K": [864, 1152],
    "21:9|1K": [1536, 656],
    "1:1|2K": [2048, 2048],
    "16:9|2K": [2048, 1152],
    "9:16|2K": [1152, 2048],
    "4:3|2K": [2048, 1536],
    "3:4|2K": [1536, 2048],
    "21:9|2K": [2048, 880],
  };

  const MINIMAX_SAMPLERS = [
    "res_multistep", "euler", "euler_ancestral", "dpmpp_2m", "dpmpp_2m_sde",
    "dpmpp_sde", "dpmpp_3m_sde", "heun", "heunpp2", "uni_pc", "uni_pc_bh2", "lcm", "ddim",
  ];

  const MINIMAX_SCHEDULERS = [
    "simple", "beta", "normal", "karras", "exponential",
    "sgm_uniform", "ddim_uniform", "linear_quadratic", "kl_optimal",
  ];

  const HY_MT3_LANGS = [
    ["Chinese", "简体中文 (Chinese)"],
    ["Traditional Chinese", "繁体中文 (Traditional Chinese)"],
    ["English", "英语 (English)"],
    ["Japanese", "日语 (Japanese)"],
    ["Korean", "韩语 (Korean)"],
    ["Cantonese", "粤语 (Cantonese)"],
    ["French", "法语 (French)"],
    ["German", "德语 (German)"],
    ["Spanish", "西班牙语 (Spanish)"],
    ["Portuguese", "葡萄牙语 (Portuguese)"],
    ["Italian", "意大利语 (Italian)"],
    ["Russian", "俄语 (Russian)"],
    ["Arabic", "阿拉伯语 (Arabic)"],
    ["Thai", "泰语 (Thai)"],
    ["Vietnamese", "越南语 (Vietnamese)"],
    ["Indonesian", "印度尼西亚语 (Indonesian)"],
    ["Malay", "马来语 (Malay)"],
    ["Turkish", "土耳其语 (Turkish)"],
    ["Dutch", "荷兰语 (Dutch)"],
    ["Polish", "波兰语 (Polish)"],
    ["Czech", "捷克语 (Czech)"],
    ["Swedish", "瑞典语 (Swedish)"],
    ["Danish", "丹麦语 (Danish)"],
    ["Finnish", "芬兰语 (Finnish)"],
    ["Greek", "希腊语 (Greek)"],
    ["Hebrew", "希伯来语 (Hebrew)"],
    ["Ukrainian", "乌克兰语 (Ukrainian)"],
    ["Filipino", "菲律宾语 (Filipino)"],
    ["Persian", "波斯语 (Persian)"],
    ["Hindi", "印地语 (Hindi)"],
    ["Burmese", "缅甸语 (Burmese)"],
    ["Khmer", "高棉语 (Khmer)"],
  ];

  const HY_MT3_FORMATS = [
    ["plain", "纯文本", "标准文本与对话自然翻译"],
    ["srt", "SRT 字幕", "严格保留序号与 00:00:00,000 时间码"],
    ["json", "JSON", "锁定键名与数据结构，仅译可见文本值"],
    ["html", "HTML", "完整保留标签、属性与链接语法"],
    ["markdown", "Markdown", "完整保留标题、代码块、表格与链接语法"],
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

  function resolveMiniMaxSize(aspectRatio, resolution, customSize, width, height) {
    if (customSize) {
      const w = Math.max(256, Math.floor(Number(width || 864) / 32) * 32);
      const h = Math.max(256, Math.floor(Number(height || 480) / 32) * 32);
      return [w, h];
    }
    return MINIMAX_RESOLUTION_MAP[`${aspectRatio}|${resolution}`] || [864, 480];
  }

  function resolveFlux3Size(aspectRatio, resolution, customSize, width, height) {
    if (customSize) {
      const w = Math.max(256, Math.floor(Number(width || 1024) / 16) * 16);
      const h = Math.max(256, Math.floor(Number(height || 1024) / 16) * 16);
      return [w, h];
    }
    return FLUX3_RESOLUTION_MAP[`${aspectRatio}|${resolution}`] || [1024, 1024];
  }

  const MODELS = {
    minimax_h3: {
      id: "minimax_h3",
      workspaceMode: "creative",
      shortName: "MiniMax-H3",
      railName: "MiniMax",
      vendor: "MiniMax · Comfy-Org",
      tag: "有声视频",
      logo: "/assets/logos/minimax.svg",
      repo: "Comfy-Org/MiniMax-H3 (fl2va)",
      summary: "文生视频、首帧图生视频与首尾帧过渡生视频，同步合成原生双声道音频。",
      emptyHint: "不传图为文生视频，传首帧为图生视频，同时传首尾帧可生成起止平滑过渡视频。",
      starters: [
        ["雨夜霓虹超跑", "A cinematic tracking shot of a silver sports car speeding through a neon rain-soaked street at night. Audio: deep engine roar, rain pattering, distant thunder."],
        ["海边灯塔航拍", "Slow aerial drone shot orbiting a white coastal lighthouse at golden sunset, waves crashing against basalt cliffs. Audio: ocean surf and gentle sea breeze."],
        ["咖啡馆清晨微距", "Warm macro shot of freshly roasted espresso pouring into a ceramic cup on a wooden table by a rainy window. Audio: soft coffee pour, gentle rain outside."],
      ],
      endpoint: "/api/v1/minimax-h3/generations",
      actionLabel: "生成视频",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "202 异步队列",
      archNote: "ComfyUI 原生量化管线（INT8 DiT + NVFP4 Qwen3-VL + Video/Audio VAE）；CFG-distilled 架构（BasicGuider），无需负向提示词与 CFG 参数。",
      // [field, tier, type, defaultVal, desc]
      reqParams: [
        ["prompt", "主要", "string", "必填", "画面动作、镜头运动与环境声音描述（1..4000 字符）"],
        ["resolution", "主要", "enum", "480p", "清晰度档位：480p（极速）| 768p（官方原生高清），未指定 width/height 时生效"],
        ["aspect_ratio", "主要", "enum", "16:9", "画面比例：16:9 | 9:16 | 1:1 | 4:3 | 3:4 | 21:9，按 32 倍数自动映射分辨率"],
        ["duration_sec", "主要", "float", "5.0", "目标时长（0.5..30.0 秒），未显式传入 frame_length 时生效"],
        ["first_frame", "主要", "url|b64|file", "null", "可选首帧锚点图（图生视频；multipart 使用 first_frame_file）"],
        ["last_frame", "主要", "url|b64|file", "null", "可选尾帧插值图（与首帧配合做起止过渡；multipart 使用 last_frame_file）"],
        ["use_turbo_lora", "主要", "bool", "true", "启用官方 4 步 Turbo 加速 LoRA（关闭则自动切回 20 步标准模式）"],
        ["enable_audio", "主要", "bool", "true", "解码 Audio VAE 并封装同步双声道音轨"],
        ["width / height", "次要", "int?", "null", "自定义输出像素（256..1920，自动对齐 32 倍数）；传入时覆盖 resolution + aspect_ratio"],
        ["frame_length", "次要", "int?", "null", "精确生成帧数（5..720），自动向上对齐 17k + 5 时间网格，优先级高于 duration_sec"],
        ["fps", "次要", "float", "24.0", "输出封装帧率（8.0..60.0 fps）"],
        ["lora_strength", "次要", "float", "1.0", "Turbo LoRA 权重强度（0.0..1.5，仅 use_turbo_lora=true 生效）"],
        ["steps", "次要", "int?", "auto (4/20)", "采样步数（1..100），留空时 Turbo 默认 4 步、标准模式默认 20 步"],
        ["sampler_name", "次要", "enum", "res_multistep", "ComfyUI KSamplerSelect 采样器（支持 13 种官方枚举）"],
        ["scheduler", "次要", "enum", "simple", "ComfyUI BasicScheduler 噪声调度器（支持 9 种官方枚举）"],
        ["denoise", "次要", "float", "1.0", "扩散去噪强度（0.05..1.0）"],
        ["seed", "次要", "int?", "random", "随机种子（0..2^48-1），留空每次自动生成"],
        ["output_format", "次要", "enum", "mp4", "封装容器格式：mp4（H.264/AAC）| webm（VP9/Opus）"],
      ],
      respParams: [
        ["task_id", "string", "异步任务唯一 ID（配合 GET /api/v1/tasks/{task_id} 轮询）"],
        ["status", "enum", "queued | running | succeeded | failed"],
        ["result.url", "string", "鉴权视频直链，支持浏览器流式播放与下载"],
        ["result.width / height", "int", "32 倍数对齐后的实际视频分辨率"],
        ["result.frame_length", "int", "17k+5 对齐后的实际渲染总帧数"],
        ["result.duration_sec", "float", "实际视频时长（frame_length / fps）"],
        ["result.seed", "int", "本次渲染使用的随机种子"],
        ["result.elapsed_sec", "float", "端到端推理耗时（秒）"],
      ],
      capabilities: [
        {
          title: "标准分辨率映射表（严格 32 倍数对齐）",
          type: "matrix",
          columns: ["画面比例", "480p 极速", "768p 高清"],
          rows: MINIMAX_ASPECT_RATIOS.map((ar) => {
            const p480 = MINIMAX_RESOLUTION_MAP[`${ar}|480p`];
            const p768 = MINIMAX_RESOLUTION_MAP[`${ar}|768p`];
            return [ar, `${p480[0]} × ${p480[1]}`, `${p768[0]} × ${p768[1]}`];
          }),
        },
        {
          title: `支持的采样器 sampler_name（${MINIMAX_SAMPLERS.length} 种）`,
          type: "tags",
          items: MINIMAX_SAMPLERS,
        },
        {
          title: `支持的调度器 scheduler（${MINIMAX_SCHEDULERS.length} 种）`,
          type: "tags",
          items: MINIMAX_SCHEDULERS,
        },
        {
          title: "架构能力与约束说明",
          type: "notes",
          items: [
            "原生图像条件严格为 first_frame（首帧）与 last_frame（尾帧），未传入时自动执行纯文生视频。",
            "时间网格必须满足 17k + 5（如 73、90、107、124、141 帧），服务端自动向上对齐。",
            "蒸馏版模型采用 BasicGuider（guidance-free），不接受无效的 cfg 或 negative_prompt。",
          ],
        },
      ],
      sampleResponse: {
        task_id: "tsk_8f4c1a2e9b01",
        model: "minimax_h3",
        status: "succeeded",
        result: {
          model: "minimax_h3",
          filename: "minimax_h3_8f4c1a2e9b01.mp4",
          url: "https://your-gateway/api/v1/files/minimax_h3_8f4c1a2e9b01.mp4?api_key=...",
          width: 1344,
          height: 768,
          frame_length: 124,
          fps: 24.0,
          duration_sec: 5.17,
          steps: 4,
          sampler_name: "res_multistep",
          scheduler: "simple",
          seed: 29481726351,
          use_turbo_lora: true,
          enable_audio: true,
          output_format: "mp4",
          elapsed_sec: 42.6,
        },
      },
    },

    flux3_klein: {
      id: "flux3_klein",
      workspaceMode: "creative",
      shortName: "FLUX.3 Klein",
      railName: "FLUX.3",
      vendor: "Black Forest Labs",
      tag: "生图编辑",
      logo: "/assets/logos/flux.svg",
      repo: "black-forest-labs/flux-3-image-klein",
      summary: "16 步蒸馏高清文生图与多图融合编辑，原生支持 1K/2K/自定义 4K、10 张参考图与 0~1000 布局框。",
      emptyHint: "在下方输入画面描述或编辑指令，可拖入最多 10 张参考图（<ref_image_0>..<ref_image_9>）。",
      starters: [
        ["雨夜电影人像", "Editorial portrait of a detective under a translucent umbrella on a rain-slicked neon alley at night, 85mm lens, crisp natural skin texture."],
        ["极简静物棚拍", "Minimalist studio product photography of a frosted glass perfume bottle resting on travertine stone, soft architectural sunlight shadows, clean neutral background."],
        ["浮空岛屿概念画", "Breathtaking wide-angle concept art of a tranquil floating terraced garden above golden clouds at dawn, delicate waterfalls, ultra detailed."],
      ],
      endpoint: "/api/v1/flux3-klein/generations",
      actionLabel: "生成图像",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "200 同步 / 202 异步",
      archNote: "BF16 蒸馏版单文件 DiT + Flux2 VAE + Qwen3-VL 文本编码器，启用 auto_cpu_offload 适配 22GB L4；蒸馏版为 guidance-free，无需 guidance_scale。",
      reqParams: [
        ["prompt", "主要", "string", "必填", "画面描述或编辑指令（1..8000 字符），多图编辑可引用 <ref_image_0>..<ref_image_9>"],
        ["resolution", "主要", "enum", "1K", "清晰度档位：1K（标准高速）| 2K（超清原生），未指定 width/height 时生效"],
        ["aspect_ratio", "主要", "enum", "1:1", "画面比例：1:1 | 16:9 | 9:16 | 4:3 | 3:4 | 21:9，按 16 倍数自动映射分辨率"],
        ["num_images", "主要", "int", "1", "单次生成图像数量（1..4 张，随机种子依次 +1）"],
        ["output_format", "主要", "enum", "png", "输出编码格式：png | webp | jpeg"],
        ["reference_images", "主要", "array", "[]", "最多 10 张参考图（URL/Base64；multipart 使用 reference_files 多文件字段）"],
        ["width / height", "次要", "int?", "null", "自定义像素（256..4096，自动对齐 16 倍数，支持最高 4K）；传入时覆盖 resolution + aspect_ratio"],
        ["num_inference_steps", "次要", "int", "16", "扩散采样步数（1..50，官方蒸馏推荐 16 步）"],
        ["max_sequence_length", "次要", "int", "512", "Qwen3-VL 文本编码最大序列长度（128..1024）"],
        ["output_quality", "次要", "int", "95", "编码质量（1..100，webp/jpeg 生效，png 映射压缩等级）"],
        ["seed", "次要", "int?", "random", "基础随机种子（0..2^31-1），留空自动随机"],
        ["layout_boxes", "次要", "array?", "null", "0~1000 归一化空间布局数组 [{id, bbox?, src_bbox?, tgt_bbox?, desc?}]，最多 32 个区域"],
        ["sync", "次要", "bool", "false", "true 同步阻塞返回结果；false 入队异步执行返回 202"],
      ],
      respParams: [
        ["images[]", "array", "生成图像数组，每项含 index / filename / url / seed / width / height / format"],
        ["effective_prompt", "string", "拼接结构化 layout_boxes 后的最终送模提示词"],
        ["num_inference_steps", "int", "实际执行采样步数"],
        ["reference_count", "int", "实际注入的参考图数量"],
        ["elapsed_sec", "float", "端到端推理耗时（秒）"],
      ],
      capabilities: [
        {
          title: "标准分辨率映射表（严格 16 倍数对齐，另支持自定义最高 4096 × 4096）",
          type: "matrix",
          columns: ["画面比例", "1K 标准", "2K 超清"],
          rows: FLUX3_ASPECT_RATIOS.map((ar) => {
            const p1k = FLUX3_RESOLUTION_MAP[`${ar}|1K`];
            const p2k = FLUX3_RESOLUTION_MAP[`${ar}|2K`];
            return [ar, `${p1k[0]} × ${p1k[1]}`, `${p2k[0]} × ${p2k[1]}`];
          }),
        },
        {
          title: "多图融合编辑与布局框语法规范",
          type: "notes",
          items: [
            "多参考图按传入顺序自动绑定占位符 <ref_image_0> 至 <ref_image_9>（最多 10 张，支持文件上传与 URL/Base64 混传）。",
            "layout_boxes 每项支持 bbox（目标框）、src_bbox（参考源框）、tgt_bbox（目标落点框），坐标格式严格为 [y_min, x_min, y_max, x_max] ∈ [0, 1000]。",
            "服务端自动将合法 layout_boxes JSON 拼接至 prompt 末尾并在响应 effective_prompt 中回显。",
          ],
        },
      ],
      sampleResponse: {
        model: "flux3_klein",
        effective_prompt: "Editorial portrait under neon rain, 85mm lens.",
        num_inference_steps: 16,
        reference_count: 0,
        images: [
          {
            index: 0,
            filename: "flux3_a1b2c3d4e5f6.png",
            url: "https://your-gateway/api/v1/files/flux3_a1b2c3d4e5f6.png?api_key=...",
            seed: 882741029,
            width: 2048,
            height: 1152,
            format: "png",
          },
        ],
        elapsed_sec: 9.4,
      },
    },

    hy_mt3: {
      id: "hy_mt3",
      workspaceMode: "translate",
      shortName: "Hy-MT3-7B",
      railName: "Hy-MT3",
      vendor: "Tencent Hunyuan",
      tag: "多语精翻",
      logo: "/assets/logos/hunyuan.svg",
      repo: "tencent/Hy-MT3-7B",
      summary: "102 语种工业级高质量翻译，原生支持 SRT/JSON/HTML/Markdown 结构锁定、术语表干预与字幕批量翻译。",
      emptyHint: "在左侧输入或粘贴待译文本，右侧将实时呈现高质量译文。",
      starters: [
        ["技术架构段", "All six multimodal models are deployed behind a unified GPU gateway with automatic VRAM scheduling and zero-downtime hot residency."],
        ["影视对白段", "The fog never really lifts over this harbor, but if you wait until dawn, the lighthouse always brings the ships home."],
        ["SRT 字幕段", "1\n00:00:01,200 --> 00:00:03,800\nWelcome back to the observatory.\n\n2\n00:00:04,100 --> 00:00:07,200\nTonight, the northern lights are clearer than ever."],
      ],
      endpoint: "/api/v1/hy-mt3/translations",
      actionLabel: "开始翻译",
      contentTypeHint: "application/json",
      respModeHint: "200 同步 / 202 异步",
      archNote: "Tencent Hunyuan MT3 7B BF16 模型，遵循官方中/英双语指令模板，内置空行保护与批量推理，支持 102 语种全称直传。",
      reqParams: [
        ["text", "主要", "string?", "null", "单条待翻译文本（与 texts 二选一必填）"],
        ["texts", "主要", "string[]?", "null", "批量待翻译文本数组（≤200 条，空行原样保留不幻觉）"],
        ["target_lang", "主要", "string", "Chinese", "目标语种全称（支持 102 语种，如 Chinese / English / Japanese / Cantonese）"],
        ["source_lang", "主要", "string?", "null", "源语种全称，留空由模型自动识别源语言"],
        ["format_type", "主要", "enum", "plain", "官方结构锁定模式：plain | srt | json | html | markdown"],
        ["glossary", "主要", "object?", "null", "术语干预字典 {原术语: 指定译法}，强约束专有名词一致性"],
        ["context", "次要", "string?", "null", "背景设定或前文语境参考（≤4000 字符）"],
        ["temperature", "次要", "float", "0.2", "采样温度（0.0..2.0；设为 0 启用确定性贪婪解码）"],
        ["top_p", "次要", "float", "0.6", "核采样概率阈值（0.01..1.0，官方推荐 0.6）"],
        ["top_k", "次要", "int", "20", "Top-K 候选截断（0..100，0 表示不限）"],
        ["repetition_penalty", "次要", "float", "1.05", "重复惩罚系数（1.0..2.0，官方推荐 1.05）"],
        ["max_new_tokens", "次要", "int", "1024", "单条译文最大生成 Token 数（16..8192）"],
        ["sync", "次要", "bool", "true", "true 同步返回；大批量字幕建议设为 false 走异步任务"],
      ],
      respParams: [
        ["translated_text", "string?", "单条翻译模式下的最终译文"],
        ["translations", "string[]", "全部译文数组（与输入逐条严格对应）"],
        ["source_lang / target_lang", "string", "请求的源/目标语种标识"],
        ["count", "int", "翻译总条数"],
        ["elapsed_sec", "float", "推理总耗时（秒）"],
      ],
      capabilities: [
        {
          title: "结构锁定翻译模式 format_type（5 种）",
          type: "matrix",
          columns: ["枚举值", "模式名称", "官方保护能力"],
          rows: HY_MT3_FORMATS,
        },
        {
          title: `常用预设语种（内置 ${HY_MT3_LANGS.length} 种，API 支持 102 语种全称直传）`,
          type: "tags",
          items: HY_MT3_LANGS.map(([code]) => code),
        },
      ],
      sampleResponse: {
        model: "hy_mt3",
        source_lang: "English",
        target_lang: "Chinese",
        translated_text: "六套多模态模型统一部署在 GPU 网关之后，支持自动显存调度与零停机热驻留。",
        translations: ["六套多模态模型统一部署在 GPU 网关之后，支持自动显存调度与零停机热驻留。"],
        count: 1,
        elapsed_sec: 1.18,
      },
    },

    qwen3_asr: {
      id: "qwen3_asr",
      workspaceMode: "audio",
      shortName: "Qwen3-ASR",
      railName: "Qwen ASR",
      vendor: "Alibaba Qwen",
      tag: "语音识别",
      logo: "/assets/logos/qwen.svg",
      repo: "Qwen/Qwen3-ASR-1.7B",
      summary: "30 种核心语言 + 22 种中文方言高精度转写，支持领域热词偏置、视频自动抽音轨与毫秒级时间戳导出。",
      emptyHint: "上传音频/视频文件、或提供直链 URL / Base64，识别后可一键导出 SRT/VTT 字幕或送入翻译。",
      endpoint: "/api/v1/qwen3-asr/transcriptions",
      actionLabel: "开始识别",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "json | text | srt | vtt",
      archNote: "隔离运行在 Python 3.12 常驻守护进程（热驻留免重复加载）；支持音频及 MP4/MOV/MKV/WebM 视频输入（服务端自动 ffmpeg 提取 16kHz 单声道 WAV）。",
      reqParams: [
        ["audio / file", "主要", "url|b64|file", "必填", "音视频输入（JSON 可传 audio / audio_url / audio_base64；multipart 传 file）"],
        ["language", "主要", "enum", "auto", "auto 自动检测 + 30 种核心语言 + 22 种中文方言"],
        ["response_format", "主要", "enum", "json", "返回格式：json（结构化）| text（纯文本）| srt | vtt"],
        ["with_timestamps", "主要", "bool", "false", "串联 Qwen3-ForcedAligner 输出逐词时间戳（请求 srt/vtt 时自动启用）"],
        ["context", "次要", "string?", "null", "领域热词、人名/专有名词或前文语境偏置（≤2000 字符，官方原生 context 参数）"],
        ["max_new_tokens", "次要", "int", "1024", "单段最大解码 Token 数（64..8192）"],
        ["max_inference_batch_size", "次要", "int", "32", "推理最大微批大小（1..128）"],
        ["sync", "次要", "bool", "true", "true 同步返回；超长音视频可设为 false 走异步任务"],
      ],
      respParams: [
        ["language", "string?", "模型实际检出的语种"],
        ["text", "string", "完整语音转写文本"],
        ["timestamps[]", "array", "词/字级精确时间戳 [{text, start_time, end_time}]"],
        ["segments[]", "array", "按停顿与标点自动断句的字幕段落"],
        ["srt / vtt", "string?", "标准 SRT / WebVTT 字幕全文（启用时间戳时返回）"],
        ["elapsed_sec", "float", "端到端识别耗时（秒）"],
      ],
      capabilities: [
        {
          title: `支持的 30 种核心语言（外加 auto 自动检测）`,
          type: "tags",
          items: QWEN3_ASR_CORE_LANGS,
        },
        {
          title: `支持的 22 种中文方言与地区口音`,
          type: "tags",
          items: QWEN3_ASR_DIALECTS,
        },
        {
          title: "音视频兼容与热词增强",
          type: "notes",
          items: [
            "context 字段透传至 Qwen3ASRModel.transcribe(context=...)，可显著提升专业术语、品牌名、人名识别准确率。",
            "支持 WAV/MP3/FLAC/M4A/OGG 以及 MP4/MOV/MKV/WEBM 等视频容器，视频文件自动提取 16kHz PCM 音轨。",
          ],
        },
      ],
      sampleResponse: {
        model: "qwen3_asr",
        language: "Chinese",
        requested_language: "auto",
        text: "欢迎使用云端多模态模型网关，现在正在演示毫秒级时间戳语音识别。",
        with_timestamps: true,
        timestamps: [
          { text: "欢迎", start_time: 0.12, end_time: 0.44 },
          { text: "使用", start_time: 0.46, end_time: 0.78 },
        ],
        segments: [
          { start_time: 0.12, end_time: 4.32, text: "欢迎使用云端多模态模型网关，现在正在演示毫秒级时间戳语音识别。" },
        ],
        srt: "1\n00:00:00,120 --> 00:00:04,320\n欢迎使用云端多模态模型网关，现在正在演示毫秒级时间戳语音识别。\n",
        elapsed_sec: 1.85,
      },
    },

    qwen3_aligner: {
      id: "qwen3_aligner",
      workspaceMode: "audio",
      shortName: "Qwen3-Aligner",
      railName: "Aligner",
      vendor: "Alibaba Qwen",
      tag: "强制对齐",
      logo: "/assets/logos/qwen.svg",
      repo: "Qwen/Qwen3-ForcedAligner-0.6B",
      summary: "针对已知台词或歌词进行毫秒级音文强制对齐，严守原词不重跑 ASR，支持词级/字级时间轴与字幕导出。",
      emptyHint: "上传音视频并粘贴对应的台词或歌词原文，即可输出毫秒级精准时间轴与 SRT/VTT 字幕。",
      endpoint: "/api/v1/qwen3-aligner/alignments",
      actionLabel: "开始对齐",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "json | srt | vtt",
      archNote: "独立调用 Qwen3ForcedAligner 0.6B（不加载 1.7B ASR 权重，显存极省），严格按官方支持的 11 种语言执行强制对齐。",
      reqParams: [
        ["audio / file", "主要", "url|b64|file", "必填", "音视频输入（JSON 可传 audio / audio_url / audio_base64；multipart 传 file）"],
        ["text", "主要", "string", "必填", "已知台词或歌词原文（1..20000 字符，严格忠于原词不改写）"],
        ["language", "主要", "enum", "Chinese", "对齐语言，严格校验官方 11 种支持语言"],
        ["granularity", "主要", "enum", "word", "时间轴粒度：word（原生词/字单元）| char（强制按字符等比细分）"],
        ["response_format", "主要", "enum", "json", "返回格式：json | srt | vtt"],
        ["sync", "次要", "bool", "true", "true 同步返回；长音频可设为 false 走异步任务"],
      ],
      respParams: [
        ["alignments[]", "array", "毫秒级对齐单元数组 [{text, start_time, end_time}]"],
        ["segments[]", "array", "按停顿与标点自动断句的字幕段落"],
        ["srt / vtt", "string", "可直接导入剪辑软件的 SRT / WebVTT 字幕全文"],
        ["elapsed_sec", "float", "对齐耗时（秒）"],
      ],
      capabilities: [
        {
          title: `官方严格支持的 11 种对齐语言`,
          type: "tags",
          items: QWEN3_ALIGNER_LANGS,
        },
        {
          title: "对齐特性说明",
          type: "notes",
          items: [
            "完全独立于 ASR 推理，直接将给定歌词/脚本对齐到音轨时间戳，适合有现成文案的卡拉 OK、有声书与视频配音。",
            "granularity=char 会对英文单词等多字符原生对齐单元按字符比例进一步细分至逐字时间戳。",
          ],
        },
      ],
      sampleResponse: {
        model: "qwen3_aligner",
        language: "Chinese",
        granularity: "word",
        text: "星光落进安静的海港",
        alignments: [
          { text: "星光", start_time: 0.24, end_time: 0.72 },
          { text: "落进", start_time: 0.74, end_time: 1.18 },
          { text: "安静的", start_time: 1.2, end_time: 1.76 },
          { text: "海港", start_time: 1.78, end_time: 2.34 },
        ],
        segments: [
          { start_time: 0.24, end_time: 2.34, text: "星光落进安静的海港" },
        ],
        srt: "1\n00:00:00,240 --> 00:00:02,340\n星光落进安静的海港\n",
        vtt: "WEBVTT\n\n00:00:00.240 --> 00:00:02.340\n星光落进安静的海港\n",
        elapsed_sec: 0.62,
      },
    },

    bs_roformer: {
      id: "bs_roformer",
      workspaceMode: "audio",
      shortName: "BS-RoFormer",
      railName: "RoFormer",
      vendor: "ByteDance · UVR",
      tag: "人声分离",
      logo: "/assets/logos/bytedance.svg",
      repo: "BS-RoFormer Viperx-1297 (audio-separator)",
      summary: "SDR 12.98 高保真人声与立体声伴奏分离，支持多格式、单双轨导出、混精加速与全套 MDXC 底层精调。",
      emptyHint: "上传歌曲或视频音轨，分离完成后可直接在线试听与下载纯人声 / 纯伴奏音轨。",
      endpoint: "/api/v1/bs-roformer/separations",
      actionLabel: "分离音轨",
      contentTypeHint: "JSON / Multipart",
      respModeHint: "200 同步 / 202 异步",
      archNote: "基于 python-audio-separator[gpu] 驱动 Viperx-1297 权重，同参数签名自动热复用显存实例；兼容嵌套 mdxc_params 与 multipart 平铺字段。",
      reqParams: [
        ["audio / file", "主要", "url|b64|file", "必填", "音视频输入（JSON 可传 audio / audio_url / audio_base64；multipart 传 file）"],
        ["output_format", "主要", "enum", "wav", "输出音频格式：wav（无损）| flac（无损压缩）| mp3 | m4a"],
        ["output_single_stem", "主要", "enum?", "null", "导出音轨：null（双轨全出）| Vocals（仅人声）| Instrumental（仅伴奏）"],
        ["sample_rate", "次要", "int", "44100", "输出采样率（8000..192000 Hz）"],
        ["bitrate", "次要", "string?", "320k", "有损编码比特率（仅 mp3 / m4a 生效，如 128k / 192k / 256k / 320k）"],
        ["normalization_threshold", "次要", "float", "0.9", "峰值归一化上限阈值（0.1..1.0）"],
        ["amplification_threshold", "次要", "float", "0.0", "低音量增益放大阈值（0.0..1.0，0 关闭）"],
        ["use_autocast", "次要", "bool", "true", "GPU 环境下启用 PyTorch 自动混合精度推理加速（无 CUDA 自动关闭）"],
        ["use_soundfile", "次要", "bool", "false", "使用 soundfile 流式写盘，处理超长音频时有效防内存溢出 OOM"],
        ["invert_using_spec", "次要", "bool", "false", "启用频谱反相方式推导伴奏副轨"],
        ["mdxc_params.overlap", "次要", "int", "8", "切片重叠次数（2..50；越大分离越干净，耗时成比例增加）"],
        ["mdxc_params.segment_size", "次要", "int", "256", "推理切片窗口尺寸（32..1024）"],
        ["mdxc_params.override_model_segment_size", "次要", "bool", "false", "是否强制用 segment_size 覆盖模型 YAML 默认切片尺寸"],
        ["mdxc_params.batch_size", "次要", "int", "1", "单次并行切片批大小（1..16）"],
        ["mdxc_params.pitch_shift", "次要", "int", "0", "分离前临时升降调半音数（-12..+12），可改善极端高/低音人声"],
        ["sync", "次要", "bool", "false", "长音频默认关闭走异步队列防网关超时"],
      ],
      respParams: [
        ["stems[]", "array", "分离出的音轨列表 [{stem, filename, url, format}]"],
        ["output_format", "string", "实际输出音频封装格式"],
        ["sample_rate", "int", "输出采样率（Hz）"],
        ["elapsed_sec", "float", "音轨分离总耗时（秒）"],
      ],
      capabilities: [
        {
          title: "输出编码与音轨模式",
          type: "matrix",
          columns: ["参数", "支持枚举", "说明"],
          rows: [
            ["output_format", "wav / flac / mp3 / m4a", "WAV/FLAC 为无损母带级输出，MP3/M4A 支持 bitrate 控制"],
            ["output_single_stem", "null / Vocals / Instrumental", "null 同时返回 Vocals 与 Instrumental 双轨"],
            ["mdxc_params", "segment_size, overlap, batch_size, pitch_shift, override_model_segment_size", "JSON 可嵌套传入，Multipart 亦可直接平铺字段名传入"],
          ],
        },
        {
          title: "性能优化开关",
          type: "notes",
          items: [
            "use_autocast=true 在 L4/A100 上可大幅提速并降低显存峰值，在纯 CPU 环境自动安全降级关闭。",
            "use_soundfile=true 适用于 10 分钟以上播客/演唱会整轨分离，避免 pydub 整轨驻留内存导致 OOM。",
          ],
        },
      ],
      sampleResponse: {
        model: "bs_roformer",
        output_format: "wav",
        sample_rate: 44100,
        stems: [
          {
            stem: "Vocals",
            filename: "roformer_9c21ab_vocals_0.wav",
            url: "https://your-gateway/api/v1/files/roformer_9c21ab_vocals_0.wav?api_key=...",
            format: "wav",
          },
          {
            stem: "Instrumental",
            filename: "roformer_9c21ab_instrumental_1.wav",
            url: "https://your-gateway/api/v1/files/roformer_9c21ab_instrumental_1.wav?api_key=...",
            format: "wav",
          },
        ],
        elapsed_sec: 14.3,
      },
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
          lines.push("", "# 轮询异步任务结果", `curl '${origin}/api/v1/tasks/<TASK_ID>' -H 'X-API-Key: ${escapeShellSingle(key)}'`);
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
        out.push("", "# 轮询异步任务结果", `curl '${origin}/api/v1/tasks/<TASK_ID>' -H 'X-API-Key: ${escapeShellSingle(key)}'`);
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
    MINIMAX_ASPECT_RATIOS,
    MINIMAX_RESOLUTIONS,
    MINIMAX_RESOLUTION_MAP,
    FLUX3_ASPECT_RATIOS,
    FLUX3_RESOLUTIONS,
    FLUX3_RESOLUTION_MAP,
    MINIMAX_SAMPLERS,
    MINIMAX_SCHEDULERS,
    HY_MT3_LANGS,
    HY_MT3_FORMATS,
    QWEN3_ASR_CORE_LANGS,
    QWEN3_ASR_DIALECTS,
    QWEN3_ALIGNER_LANGS,
    resolveMiniMaxSize,
    resolveFlux3Size,
    generateSnippet,
  };
})();

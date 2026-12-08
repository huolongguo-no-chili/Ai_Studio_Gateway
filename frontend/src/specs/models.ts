import type { LocalMediaEntry, ModelId, StageKind } from '@/types/gateway'

export interface SelectOption {
  value: string
  label: string
  hint?: string
}

export type ParamControlKind = 'resolution_ratio' | 'chips' | 'select' | 'slider' | 'switch' | 'text'

export interface ParamControlDef {
  key: string
  label: string
  kind: ParamControlKind
  hint?: string
  // chips / select
  options?: SelectOption[]
  // slider
  min?: number
  max?: number
  step?: number
  unit?: string
  nullable?: boolean
  nullPlaceholder?: string
  // text
  multiline?: boolean
  rows?: number
  placeholder?: string
  numeric?: boolean
  // resolution_ratio
  resolutions?: SelectOption[]
  aspectRatios?: string[]
  alignMultiple?: number
  maxCustomPx?: number
}

export interface CapabilityBlock {
  title: string
  type: 'matrix' | 'tags' | 'notes'
  columns?: string[]
  rows?: string[][]
  items?: string[]
}

export interface ModelSpecConfig {
  id: ModelId
  stageKind: StageKind
  shortName: string
  railName: string
  vendor: string
  tag: string
  logo: string
  repo: string
  endpoint: string
  actionLabel: string
  contentTypeHint: string
  respModeHint: string
  summary: string
  emptyHint: string
  starters: Array<{ title: string; text: string }>
  defaults: Record<string, unknown>
  primaryControls: ParamControlDef[]
  secondaryControls: ParamControlDef[]
  reqParams: Array<[string, string, string, string, string]>
  respParams: Array<[string, string, string]>
  capabilities: CapabilityBlock[]
  sampleResponse: Record<string, unknown>
}

export const MODEL_ORDER: ModelId[] = [
  'minimax_h3',
  'flux3_klein',
  'hy_mt3',
  'qwen3_asr',
  'qwen3_aligner',
  'bs_roformer',
]

export const MINIMAX_ASPECT_RATIOS = ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9']
export const MINIMAX_RESOLUTION_MAP: Record<string, [number, number]> = {
  '16:9|480p': [864, 480],
  '9:16|480p': [480, 864],
  '1:1|480p': [640, 640],
  '4:3|480p': [736, 544],
  '3:4|480p': [544, 736],
  '21:9|480p': [1024, 448],
  '16:9|768p': [1344, 768],
  '9:16|768p': [768, 1344],
  '1:1|768p': [960, 960],
  '4:3|768p': [1024, 768],
  '3:4|768p': [768, 1024],
  '21:9|768p': [1536, 672],
}

export const FLUX3_ASPECT_RATIOS = ['1:1', '16:9', '9:16', '4:3', '3:4', '21:9']
export const FLUX3_RESOLUTION_MAP: Record<string, [number, number]> = {
  '1:1|1K': [1024, 1024],
  '16:9|1K': [1360, 768],
  '9:16|1K': [768, 1360],
  '4:3|1K': [1152, 864],
  '3:4|1K': [864, 1152],
  '21:9|1K': [1536, 656],
  '1:1|2K': [2048, 2048],
  '16:9|2K': [2048, 1152],
  '9:16|2K': [1152, 2048],
  '4:3|2K': [2048, 1536],
  '3:4|2K': [1536, 2048],
  '21:9|2K': [2048, 880],
}

export const MINIMAX_SAMPLERS = [
  'res_multistep',
  'euler',
  'euler_ancestral',
  'dpmpp_2m',
  'dpmpp_2m_sde',
  'dpmpp_sde',
  'dpmpp_3m_sde',
  'heun',
  'heunpp2',
  'uni_pc',
  'uni_pc_bh2',
  'lcm',
  'ddim',
]

export const MINIMAX_SCHEDULERS = [
  'simple',
  'beta',
  'normal',
  'karras',
  'exponential',
  'sgm_uniform',
  'ddim_uniform',
  'linear_quadratic',
  'kl_optimal',
]

export const HY_MT3_LANGS: Array<[string, string]> = [
  ['Chinese', '简体中文 (Chinese)'],
  ['Traditional Chinese', '繁体中文 (Traditional Chinese)'],
  ['English', '英语 (English)'],
  ['Japanese', '日语 (Japanese)'],
  ['Korean', '韩语 (Korean)'],
  ['Cantonese', '粤语 (Cantonese)'],
  ['French', '法语 (French)'],
  ['German', '德语 (German)'],
  ['Spanish', '西班牙语 (Spanish)'],
  ['Portuguese', '葡萄牙语 (Portuguese)'],
  ['Italian', '意大利语 (Italian)'],
  ['Russian', '俄语 (Russian)'],
  ['Arabic', '阿拉伯语 (Arabic)'],
  ['Thai', '泰语 (Thai)'],
  ['Vietnamese', '越南语 (Vietnamese)'],
  ['Indonesian', '印度尼西亚语 (Indonesian)'],
  ['Malay', '马来语 (Malay)'],
  ['Turkish', '土耳其语 (Turkish)'],
  ['Dutch', '荷兰语 (Dutch)'],
  ['Polish', '波兰语 (Polish)'],
  ['Czech', '捷克语 (Czech)'],
  ['Swedish', '瑞典语 (Swedish)'],
  ['Danish', '丹麦语 (Danish)'],
  ['Finnish', '芬兰语 (Finnish)'],
  ['Greek', '希腊语 (Greek)'],
  ['Hebrew', '希伯来语 (Hebrew)'],
  ['Ukrainian', '乌克兰语 (Ukrainian)'],
  ['Filipino', '菲律宾语 (Filipino)'],
  ['Persian', '波斯语 (Persian)'],
  ['Hindi', '印地语 (Hindi)'],
  ['Burmese', '缅甸语 (Burmese)'],
  ['Khmer', '高棉语 (Khmer)'],
]

export const QWEN3_ASR_CORE_LANGS = [
  'Chinese', 'English', 'Cantonese', 'Arabic', 'German', 'French', 'Spanish',
  'Portuguese', 'Indonesian', 'Italian', 'Korean', 'Russian', 'Thai',
  'Vietnamese', 'Japanese', 'Turkish', 'Hindi', 'Malay', 'Dutch', 'Swedish',
  'Danish', 'Finnish', 'Polish', 'Czech', 'Filipino', 'Persian', 'Greek',
  'Hungarian', 'Macedonian', 'Romanian',
]

export const QWEN3_ASR_DIALECTS = [
  'Anhui', 'Dongbei', 'Fujian', 'Gansu', 'Guizhou', 'Hebei', 'Henan',
  'Hubei', 'Hunan', 'Jiangxi', 'Ningxia', 'Shandong', 'Shaanxi', 'Shanxi',
  'Sichuan', 'Tianjin', 'Yunnan', 'Zhejiang',
  'Cantonese (Hong Kong)', 'Cantonese (Guangdong)', 'Wu', 'Minnan',
]

export const QWEN3_ALIGNER_LANGS = [
  'Chinese', 'English', 'Cantonese', 'Japanese', 'Korean',
  'French', 'German', 'Italian', 'Portuguese', 'Russian', 'Spanish',
]

export function resolveMiniMaxSize(
  aspectRatio: string,
  resolution: string,
  customSize: boolean,
  width?: number | null,
  height?: number | null,
): [number, number] {
  if (customSize) {
    const w = Math.max(256, Math.min(1920, Math.floor(Number(width || 864) / 32) * 32))
    const h = Math.max(256, Math.min(1920, Math.floor(Number(height || 480) / 32) * 32))
    return [w, h]
  }
  return MINIMAX_RESOLUTION_MAP[`${aspectRatio}|${resolution}`] || [864, 480]
}

export function alignMiniMaxFrames(rawFrames: number): number {
  const clamped = Math.max(5, Math.min(719, Math.round(rawFrames)))
  const rem = (clamped - 5) % 17
  return Math.min(719, rem === 0 ? clamped : clamped + (17 - rem))
}

export function resolveFlux3Size(
  aspectRatio: string,
  resolution: string,
  customSize: boolean,
  width?: number | null,
  height?: number | null,
): [number, number] {
  if (customSize) {
    const w = Math.max(256, Math.min(4096, Math.floor(Number(width || 1024) / 16) * 16))
    const h = Math.max(256, Math.min(4096, Math.floor(Number(height || 1024) / 16) * 16))
    return [w, h]
  }
  return FLUX3_RESOLUTION_MAP[`${aspectRatio}|${resolution}`] || [1024, 1024]
}

export const MODEL_SPECS: Record<ModelId, ModelSpecConfig> = {
  minimax_h3: {
    id: 'minimax_h3',
    stageKind: 'visual',
    shortName: 'MiniMax-H3',
    railName: 'MiniMax',
    vendor: 'MiniMax · Comfy-Org',
    tag: '有声视频',
    logo: '/logos/minimax.svg',
    repo: 'Comfy-Org/MiniMax-H3 (fl2va)',
    endpoint: '/api/v1/minimax-h3/generations',
    actionLabel: '生成视频',
    contentTypeHint: 'JSON / Multipart',
    respModeHint: '200 同步 / 202 异步',
    summary: '文生视频、首帧图生视频与首尾帧过渡生视频，同步合成原生双声道音轨。',
    emptyHint: '不传图为文生视频，传首帧为图生视频，同时传首尾帧可生成平滑过渡视频。生成后请及时下载到本地。',
    starters: [
      {
        title: '雨夜霓虹超跑',
        text: 'A cinematic tracking shot of a silver sports car speeding through a neon rain-soaked street at night. Audio: deep engine roar, rain pattering, distant thunder.',
      },
      {
        title: '海边灯塔航拍',
        text: 'Slow aerial drone shot orbiting a white coastal lighthouse at golden sunset, waves crashing against basalt cliffs. Audio: ocean surf and gentle sea breeze.',
      },
      {
        title: '咖啡馆清晨微距',
        text: 'Warm macro shot of freshly roasted espresso pouring into a ceramic cup on a wooden table by a rainy window. Audio: soft coffee pour, gentle rain outside.',
      },
    ],
    defaults: {
      prompt: '',
      resolution: '480p',
      aspect_ratio: '16:9',
      custom_size: false,
      width: 864,
      height: 480,
      duration_sec: 5.0,
      use_turbo_lora: true,
      enable_audio: true,
      output_format: 'mp4',
      frame_length: '',
      fps: 24,
      lora_strength: 1.0,
      steps: '',
      sampler_name: 'res_multistep',
      scheduler: 'simple',
      denoise: 1.0,
      seed: '',
      sync: false,
    },
    primaryControls: [
      {
        key: 'resolution_ratio',
        label: '画面比例与清晰度',
        kind: 'resolution_ratio',
        resolutions: [
          { value: '480p', label: '480P 极速' },
          { value: '768p', label: '768P 高清' },
        ],
        aspectRatios: MINIMAX_ASPECT_RATIOS,
        alignMultiple: 32,
        maxCustomPx: 1920,
      },
      {
        key: 'duration_sec',
        label: '目标时长',
        kind: 'slider',
        min: 0.5,
        max: 30,
        step: 0.5,
        unit: 's',
        hint: '服务端按 fps 自动向上对齐 17k + 5 帧网格 (0.5..30.0s)',
      },
      {
        key: 'use_turbo_lora',
        label: '4 步 Turbo LoRA 加速',
        kind: 'switch',
        hint: '开启默认 4 步极速出片；关闭切换 20 步标准采样',
      },
      {
        key: 'enable_audio',
        label: '同步合成双声道音频',
        kind: 'switch',
        hint: '解码原生 Audio VAE 并封装环境声效',
      },
    ],
    secondaryControls: [
      {
        key: 'output_format',
        label: '输出封装容器',
        kind: 'chips',
        options: [
          { value: 'mp4', label: 'MP4 (H.264)' },
          { value: 'webm', label: 'WebM (VP9)' },
        ],
      },
      {
        key: 'fps',
        label: '输出帧率 (FPS)',
        kind: 'slider',
        min: 8,
        max: 60,
        step: 1,
        unit: 'fps',
      },
      {
        key: 'frame_length',
        label: '精确总帧数 (可选覆盖时长)',
        kind: 'text',
        numeric: true,
        placeholder: '留空按时长自动换算 (5..719，对齐 17k+5)',
      },
      {
        key: 'lora_strength',
        label: 'Turbo LoRA 强度',
        kind: 'slider',
        min: 0,
        max: 1.5,
        step: 0.05,
      },
      {
        key: 'steps',
        label: '自定义采样步数',
        kind: 'text',
        numeric: true,
        placeholder: '留空自动 (Turbo=4 / 标准=20)',
      },
      {
        key: 'sampler_name',
        label: 'ComfyUI 采样器',
        kind: 'select',
        options: MINIMAX_SAMPLERS.map((s) => ({ value: s, label: s })),
      },
      {
        key: 'scheduler',
        label: '噪声调度器',
        kind: 'select',
        options: MINIMAX_SCHEDULERS.map((s) => ({ value: s, label: s })),
      },
      {
        key: 'denoise',
        label: '去噪强度 (Denoise)',
        kind: 'slider',
        min: 0.05,
        max: 1.0,
        step: 0.05,
      },
      {
        key: 'seed',
        label: '随机种子 (Seed)',
        kind: 'text',
        numeric: true,
        placeholder: '留空每次自动随机生成',
      },
      {
        key: 'sync',
        label: '同步阻塞等待响应',
        kind: 'switch',
        hint: 'Web 控制台推荐保持关闭（走 202 异步队列防网关超时）',
      },
    ],
    reqParams: [
      ['prompt', '主要', 'string', '必填', '画面动作、镜头运动与环境声音描述（1..4000 字符）'],
      ['resolution', '主要', 'enum', '480p', '清晰度档位：480p（极速）| 768p（原生高清）'],
      ['aspect_ratio', '主要', 'enum', '16:9', '画面比例：16:9 | 9:16 | 1:1 | 4:3 | 3:4 | 21:9（32px 对齐）'],
      ['duration_sec', '主要', 'float', '5.0', '目标时长（0.5..30.0 秒），未传 frame_length 时生效'],
      ['first_frame', '主要', 'url|b64|file', 'null', '可选首帧图（multipart 传 first_frame_file）'],
      ['last_frame', '主要', 'url|b64|file', 'null', '可选尾帧图（multipart 传 last_frame_file）'],
      ['use_turbo_lora', '主要', 'bool', 'true', '启用官方 4 步 Turbo LoRA 加速'],
      ['enable_audio', '主要', 'bool', 'true', '解码 Audio VAE 并封装双声道音轨'],
      ['width / height', '次要', 'int?', 'null', '自定义像素（256..1920，对齐 32 倍数）'],
      ['frame_length', '次要', 'int?', 'null', '精确帧数（5..720，自动对齐 17k+5 网格，最大 719）'],
      ['fps', '次要', 'float', '24.0', '视频帧率（8.0..60.0）'],
      ['lora_strength', '次要', 'float', '1.0', 'Turbo LoRA 权重强度（0.0..1.5）'],
      ['steps', '次要', 'int?', 'auto', '采样步数（留空 Turbo=4 / 标准=20）'],
      ['sampler_name', '次要', 'enum', 'res_multistep', 'ComfyUI 采样器（13 种官方枚举）'],
      ['scheduler', '次要', 'enum', 'simple', 'ComfyUI 调度器（9 种官方枚举）'],
      ['denoise', '次要', 'float', '1.0', '去噪强度（0.05..1.0）'],
      ['seed', '次要', 'int?', 'random', '随机种子（0..2^48-1）'],
      ['output_format', '次要', 'enum', 'mp4', '封装格式：mp4 | webm'],
      ['sync', '次要', 'bool', 'false', '是否同步等待结果返回（默认 false 走 202 异步队列）'],
    ],
    respParams: [
      ['task_id', 'string', '任务唯一 ID（持久化存入 PostgreSQL）'],
      ['status', 'enum', 'queued | running | succeeded | failed | cancelled'],
      ['has_ephemeral_media / media_available', 'bool', '标记产物视频当前会话是否仍在磁盘可供下载'],
      ['result.url', 'string?', '当前算力会话有效期内签发的流式播放与下载直链'],
      ['result.width / height / frame_length / seed', 'int', '持久落库的结构化生成元数据'],
    ],
    capabilities: [
      {
        title: '标准分辨率映射表（严格 32 倍数对齐）',
        type: 'matrix',
        columns: ['画面比例', '480P 极速', '768P 高清'],
        rows: MINIMAX_ASPECT_RATIOS.map((ar) => {
          const p480 = MINIMAX_RESOLUTION_MAP[`${ar}|480p`]
          const p768 = MINIMAX_RESOLUTION_MAP[`${ar}|768p`]
          return [ar, `${p480[0]} × ${p480[1]}`, `${p768[0]} × ${p768[1]}`]
        }),
      },
      {
        title: '持久化与临时媒体策略',
        type: 'notes',
        items: [
          '任务参数、时间线与结果元数据全量写入海外 PostgreSQL 数据库；生成的 MP4/WebM 视频流不入库，请在当前实例有效期内及时下载。',
          '帧数网格严格对齐 17k + 5（如 73、90、107、124 帧，最大 719 帧）。',
        ],
      },
    ],
    sampleResponse: {
      task_id: '8f4c1a2e9b014d22a711e0c9b8120312',
      model: 'minimax_h3',
      status: 'succeeded',
      has_ephemeral_media: true,
      media_available: true,
      result: {
        model: 'minimax_h3',
        filename: 'minimax_h3_8f4c1a2e9b014d22a711e0c9b8120312.mp4',
        url: 'https://your-gateway/api/v1/files/minimax_h3_8f4c1a2e9b014d22a711e0c9b8120312.mp4?exp=...&sig=...',
        width: 1344,
        height: 768,
        frame_length: 124,
        fps: 24.0,
        duration_sec: 5.17,
        steps: 4,
        seed: 29481726351,
        output_format: 'mp4',
        elapsed_sec: 42.6,
      },
    },
  },

  flux3_klein: {
    id: 'flux3_klein',
    stageKind: 'visual',
    shortName: 'FLUX.3 Klein',
    railName: 'FLUX.3',
    vendor: 'Black Forest Labs',
    tag: '生图编辑',
    logo: '/logos/flux.svg',
    repo: 'black-forest-labs/flux-3-image-klein',
    endpoint: '/api/v1/flux3-klein/generations',
    actionLabel: '生成图像',
    contentTypeHint: 'JSON / Multipart',
    respModeHint: '200 同步 / 202 异步',
    summary: '16 步蒸馏高清文生图与多图融合编辑，原生支持 1K/2K/4K、最多 10 张参考图与 0~1000 布局框。',
    emptyHint: '在下方输入画面描述或编辑指令，可附加最多 10 张参考图（<ref_image_0>..<ref_image_9>）。生成后请及时下载。',
    starters: [
      {
        title: '雨夜电影人像',
        text: 'Editorial portrait of a detective under a translucent umbrella on a rain-slicked neon alley at night, 85mm lens, crisp natural skin texture.',
      },
      {
        title: '极简静物棚拍',
        text: 'Minimalist studio product photography of a frosted glass perfume bottle resting on travertine stone, soft architectural sunlight shadows, clean neutral background.',
      },
      {
        title: '浮空岛屿概念画',
        text: 'Breathtaking wide-angle concept art of a tranquil floating terraced garden above golden clouds at dawn, delicate waterfalls, ultra detailed.',
      },
    ],
    defaults: {
      prompt: '',
      resolution: '1K',
      aspect_ratio: '1:1',
      custom_size: false,
      width: 1024,
      height: 1024,
      num_images: 1,
      output_format: 'png',
      num_inference_steps: 16,
      max_sequence_length: 512,
      output_quality: 95,
      seed: '',
      layout_boxes_raw: '',
      sync: false,
    },
    primaryControls: [
      {
        key: 'resolution_ratio',
        label: '画面比例与清晰度',
        kind: 'resolution_ratio',
        resolutions: [
          { value: '1K', label: '1K 标准' },
          { value: '2K', label: '2K 超清' },
        ],
        aspectRatios: FLUX3_ASPECT_RATIOS,
        alignMultiple: 16,
        maxCustomPx: 4096,
      },
      {
        key: 'num_images',
        label: '单次生成张数',
        kind: 'chips',
        options: [
          { value: '1', label: '1 张' },
          { value: '2', label: '2 张' },
          { value: '3', label: '3 张' },
          { value: '4', label: '4 张' },
        ],
      },
      {
        key: 'output_format',
        label: '图像编码格式',
        kind: 'chips',
        options: [
          { value: 'png', label: 'PNG 无损' },
          { value: 'webp', label: 'WebP' },
          { value: 'jpeg', label: 'JPEG' },
        ],
      },
    ],
    secondaryControls: [
      {
        key: 'num_inference_steps',
        label: '推理采样步数',
        kind: 'slider',
        min: 1,
        max: 50,
        step: 1,
        hint: '官方蒸馏权重推荐 16 步',
      },
      {
        key: 'max_sequence_length',
        label: '文本编码最大长度',
        kind: 'slider',
        min: 128,
        max: 1024,
        step: 64,
      },
      {
        key: 'output_quality',
        label: '图像压缩质量',
        kind: 'slider',
        min: 1,
        max: 100,
        step: 1,
        unit: '%',
      },
      {
        key: 'seed',
        label: '基础随机种子 (Seed)',
        kind: 'text',
        numeric: true,
        placeholder: '留空每次自动随机生成',
      },
      {
        key: 'layout_boxes_raw',
        label: '空间布局框 JSON (layout_boxes)',
        kind: 'text',
        multiline: true,
        rows: 3,
        placeholder: '可选 JSON 数组，如 [{"id":"obj1","bbox":[100,200,800,700],"desc":"主体"}]',
      },
      {
        key: 'sync',
        label: '同步阻塞等待响应',
        kind: 'switch',
        hint: 'Web 控制台推荐保持关闭（走 202 异步防 Cloudflare 100s 超时）',
      },
    ],
    reqParams: [
      ['prompt', '主要', 'string', '必填', '画面描述或编辑指令（支持 <ref_image_0>..<ref_image_9>）'],
      ['resolution', '主要', 'enum', '1K', '清晰度档位：1K | 2K'],
      ['aspect_ratio', '主要', 'enum', '1:1', '画面比例：1:1 | 16:9 | 9:16 | 4:3 | 3:4 | 21:9（16px 对齐）'],
      ['num_images', '主要', 'int', '1', '生成张数（1..4）'],
      ['output_format', '主要', 'enum', 'png', '输出格式：png | webp | jpeg'],
      ['reference_images', '主要', 'array', '[]', '最多 10 张参考图（multipart 使用 reference_files）'],
      ['width / height', '次要', 'int?', 'null', '自定义像素（256..4096，对齐 16 倍数）'],
      ['num_inference_steps', '次要', 'int', '16', '扩散采样步数（1..50）'],
      ['max_sequence_length', '次要', 'int', '512', 'Qwen3-VL 文本编码序列上限（128..1024）'],
      ['output_quality', '次要', 'int', '95', '图像编码质量（1..100）'],
      ['seed', '次要', 'int?', 'random', '随机种子（0..2^31-1）'],
      ['layout_boxes', '次要', 'array?', 'null', '0~1000 归一化布局框数组'],
      ['sync', '次要', 'bool', 'false', '是否同步阻塞返回'],
    ],
    respParams: [
      ['images[]', 'array', '生成图像元数据列表（index, filename, url, seed, width, height, format）'],
      ['effective_prompt', 'string', '合并 layout_boxes 后的完整提示词'],
      ['elapsed_sec', 'float', '端到端推理耗时（秒）'],
    ],
    capabilities: [
      {
        title: '标准分辨率映射表（严格 16 倍数对齐，支持自定义最高 4096×4096）',
        type: 'matrix',
        columns: ['画面比例', '1K 标准', '2K 超清'],
        rows: FLUX3_ASPECT_RATIOS.map((ar) => {
          const p1k = FLUX3_RESOLUTION_MAP[`${ar}|1K`]
          const p2k = FLUX3_RESOLUTION_MAP[`${ar}|2K`]
          return [ar, `${p1k[0]} × ${p1k[1]}`, `${p2k[0]} × ${p2k[1]}`]
        }),
      },
    ],
    sampleResponse: {
      model: 'flux3_klein',
      effective_prompt: 'Editorial portrait under neon rain, 85mm lens.',
      num_inference_steps: 16,
      reference_count: 0,
      images: [
        {
          index: 0,
          filename: 'flux3_a1b2c3d4e5f6.png',
          url: 'https://your-gateway/api/v1/files/flux3_a1b2c3d4e5f6.png?exp=...&sig=...',
          seed: 882741029,
          width: 2048,
          height: 1152,
          format: 'png',
        },
      ],
      elapsed_sec: 9.4,
    },
  },

  hy_mt3: {
    id: 'hy_mt3',
    stageKind: 'translate',
    shortName: 'Hy-MT3-7B',
    railName: 'Hy-MT3',
    vendor: 'Tencent Hunyuan',
    tag: '多语精翻',
    logo: '/logos/hunyuan.svg',
    repo: 'tencent/Hy-MT3-7B',
    endpoint: '/api/v1/hy-mt3/translations',
    actionLabel: '开始翻译',
    contentTypeHint: 'application/json',
    respModeHint: '200 同步 / 202 异步',
    summary: '102 语种工业级精翻，原生支持 SRT/JSON/HTML/Markdown 结构锁定、术语表干预与批量翻译，译文持久落库。',
    emptyHint: '在左侧输入待译文本或字幕，译文将实时展示并自动持久化存入 PostgreSQL。',
    starters: [
      {
        title: '技术架构段',
        text: 'All six multimodal models are deployed behind a unified GPU gateway with normalized PostgreSQL persistence and zero-layout-shift controls.',
      },
      {
        title: '影视对白段',
        text: 'The fog never really lifts over this harbor, but if you wait until dawn, the lighthouse always brings the ships home.',
      },
      {
        title: 'SRT 字幕段',
        text: '1\n00:00:01,200 --> 00:00:03,800\nWelcome back to the observatory.\n\n2\n00:00:04,100 --> 00:00:07,200\nTonight, the northern lights are clearer than ever.',
      },
    ],
    defaults: {
      text: '',
      batch_mode: false,
      source_lang: '',
      target_lang: 'Chinese',
      format_type: 'plain',
      glossary_raw: '',
      context: '',
      temperature: 0.2,
      top_p: 0.6,
      top_k: 20,
      repetition_penalty: 1.05,
      max_new_tokens: 1024,
      sync: false,
    },
    primaryControls: [
      {
        key: 'source_lang',
        label: '源语言',
        kind: 'select',
        options: [
          { value: '', label: '自动检测 (Auto Detect)' },
          ...HY_MT3_LANGS.map(([v, l]) => ({ value: v, label: l })),
        ],
      },
      {
        key: 'target_lang',
        label: '目标语言',
        kind: 'select',
        options: HY_MT3_LANGS.map(([v, l]) => ({ value: v, label: l })),
      },
      {
        key: 'format_type',
        label: '结构锁定模式',
        kind: 'chips',
        options: [
          { value: 'plain', label: '纯文本' },
          { value: 'srt', label: 'SRT 字幕' },
          { value: 'json', label: 'JSON' },
          { value: 'html', label: 'HTML' },
          { value: 'markdown', label: 'Markdown' },
        ],
      },
      {
        key: 'batch_mode',
        label: '按行批量数组模式 (texts[])',
        kind: 'switch',
        hint: '开启后按换行拆分为 texts 数组逐条对齐翻译（≤200 行）',
      },
      {
        key: 'glossary_raw',
        label: '术语干预表 (每行 原词=译法)',
        kind: 'text',
        multiline: true,
        rows: 3,
        placeholder: '例如：\nVRAM=显存\nGateway=推理网关',
      },
    ],
    secondaryControls: [
      {
        key: 'context',
        label: '背景语境参考 (Context)',
        kind: 'text',
        multiline: true,
        rows: 2,
        placeholder: '提供作品设定、领域背景或前文摘要（≤4000 字符）',
      },
      {
        key: 'temperature',
        label: '采样温度 (Temperature)',
        kind: 'slider',
        min: 0,
        max: 2.0,
        step: 0.05,
        hint: '0 表示确定性贪婪解码',
      },
      {
        key: 'top_p',
        label: '核采样阈值 (Top-P)',
        kind: 'slider',
        min: 0.01,
        max: 1.0,
        step: 0.01,
      },
      {
        key: 'top_k',
        label: '候选截断 (Top-K)',
        kind: 'slider',
        min: 0,
        max: 100,
        step: 1,
      },
      {
        key: 'repetition_penalty',
        label: '重复惩罚系数',
        kind: 'slider',
        min: 1.0,
        max: 2.0,
        step: 0.05,
      },
      {
        key: 'max_new_tokens',
        label: '单条最大生成 Token 数',
        kind: 'slider',
        min: 16,
        max: 8192,
        step: 16,
      },
      {
        key: 'sync',
        label: '同步阻塞等待响应',
        kind: 'switch',
        hint: 'Web 控制台默认关闭（走异步队列防网关超时）',
      },
    ],
    reqParams: [
      ['text / texts', '主要', 'string | string[]', '必填', '单条待译文本或最多 200 条批量文本数组'],
      ['target_lang', '主要', 'string', 'Chinese', '目标语种全称（支持 102 语种）'],
      ['source_lang', '主要', 'string?', 'null', '源语种全称，留空自动识别'],
      ['format_type', '主要', 'enum', 'plain', '结构锁定：plain | srt | json | html | markdown'],
      ['glossary', '主要', 'object?', 'null', '术语字典 {原词: 指定译法}'],
      ['context', '次要', 'string?', 'null', '背景上下文参考（≤4000 字符）'],
      ['temperature / top_p / top_k', '次要', 'number', '0.2 / 0.6 / 20', '解码采样超参'],
      ['repetition_penalty', '次要', 'float', '1.05', '重复惩罚系数（1.0..2.0）'],
      ['max_new_tokens', '次要', 'int', '1024', '最大输出 Token 数（16..8192）'],
      ['sync', '次要', 'bool', 'true', 'REST 默认 true；Web 默认 false'],
    ],
    respParams: [
      ['translated_text', 'string?', '单条模式完整译文（持久保存于 PostgreSQL）'],
      ['translations', 'string[]', '逐条译文数组'],
      ['count / elapsed_sec', 'number', '总条数与推理耗时'],
    ],
    capabilities: [
      {
        title: '结构锁定模式（5 种）',
        type: 'matrix',
        columns: ['枚举值', '适用格式', '保护规则'],
        rows: [
          ['plain', '自然段落', '忠实流畅翻译正文与对话'],
          ['srt', 'SRT 字幕', '严格锁定字幕序号与时间轴不偏移'],
          ['json', 'JSON 配置', '锁定键名与层级结构，仅翻译字符串值'],
          ['html', 'HTML 片段', '保留 DOM 标签与属性'],
          ['markdown', 'Markdown 文档', '保留代码块、表格、标题与链接语法'],
        ],
      },
    ],
    sampleResponse: {
      model: 'hy_mt3',
      source_lang: 'English',
      target_lang: 'Chinese',
      translated_text: '六套多模态模型统一部署在 GPU 网关之后，配备规范化 PostgreSQL 持久化与零布局偏移控制。',
      translations: ['六套多模态模型统一部署在 GPU 网关之后，配备规范化 PostgreSQL 持久化与零布局偏移控制。'],
      count: 1,
      elapsed_sec: 1.18,
    },
  },

  qwen3_asr: {
    id: 'qwen3_asr',
    stageKind: 'audio',
    shortName: 'Qwen3-ASR',
    railName: 'Qwen ASR',
    vendor: 'Alibaba Qwen',
    tag: '语音识别',
    logo: '/logos/qwen.svg',
    repo: 'Qwen/Qwen3-ASR-1.7B',
    endpoint: '/api/v1/qwen3-asr/transcriptions',
    actionLabel: '开始识别',
    contentTypeHint: 'JSON / Multipart',
    respModeHint: 'json | text | srt | vtt',
    summary: '30 种核心语言 + 22 种中文方言高精度语音识别，支持领域热词偏置与时间戳导出，转写文本持久入库。',
    emptyHint: '拖入或选择音视频文件（或填入公网音频 URL），识别文本与字幕将持久保存并可一键送入翻译。',
    starters: [],
    defaults: {
      language: 'auto',
      response_format: 'json',
      with_timestamps: false,
      context: '',
      max_new_tokens: 1024,
      max_inference_batch_size: 32,
      sync: false,
    },
    primaryControls: [
      {
        key: 'language',
        label: '识别语种 / 方言',
        kind: 'select',
        options: [
          { value: 'auto', label: '自动检测 (auto)' },
          ...QWEN3_ASR_CORE_LANGS.map((l) => ({ value: l, label: `${l} (核心语言)` })),
          ...QWEN3_ASR_DIALECTS.map((d) => ({ value: d, label: `${d} (中文方言)` })),
        ],
      },
      {
        key: 'response_format',
        label: '输出结构格式',
        kind: 'chips',
        options: [
          { value: 'json', label: 'JSON 结构' },
          { value: 'text', label: '纯文本' },
          { value: 'srt', label: 'SRT 字幕' },
          { value: 'vtt', label: 'VTT 字幕' },
        ],
      },
      {
        key: 'with_timestamps',
        label: '串联 Aligner 生成毫秒级时间戳',
        kind: 'switch',
        hint: '开启（或选 SRT/VTT）需同时将 Qwen3-Aligner 加载进显存',
      },
    ],
    secondaryControls: [
      {
        key: 'context',
        label: '领域热词 / 专有名词提示 (Context)',
        kind: 'text',
        multiline: true,
        rows: 3,
        placeholder: '输入人名、术语或上下文偏置词（≤2000 字符）',
      },
      {
        key: 'max_new_tokens',
        label: '单段最大解码 Token 数',
        kind: 'slider',
        min: 64,
        max: 8192,
        step: 64,
      },
      {
        key: 'max_inference_batch_size',
        label: '最大推理微批大小',
        kind: 'slider',
        min: 1,
        max: 128,
        step: 1,
      },
      {
        key: 'sync',
        label: '同步阻塞等待响应',
        kind: 'switch',
        hint: '长音频推荐保持关闭走 202 异步队列',
      },
    ],
    reqParams: [
      ['audio / file', '主要', 'url|b64|file', '必填', '音视频输入（multipart 传 file）'],
      ['language', '主要', 'enum', 'auto', 'auto + 30 核心语言 + 22 中文方言'],
      ['response_format', '主要', 'enum', 'json', 'json | text | srt | vtt'],
      ['with_timestamps', '主要', 'bool', 'false', '串联 ForcedAligner 输出时间戳'],
      ['context', '次要', 'string?', 'null', '热词与专有名词偏置（≤2000 字符）'],
      ['max_new_tokens', '次要', 'int', '1024', '单段最大 Token（64..8192）'],
      ['max_inference_batch_size', '次要', 'int', '32', '推理微批大小（1..128）'],
      ['sync', '次要', 'bool', 'true', 'REST 默认 true；Web 默认 false'],
    ],
    respParams: [
      ['text', 'string', '完整转写正文（持久存入 PostgreSQL）'],
      ['segments[] / timestamps[]', 'array', '字幕分段与词级时间轴'],
      ['srt / vtt', 'string?', '标准字幕文本'],
    ],
    capabilities: [
      {
        title: '支持的 30 种核心语言',
        type: 'tags',
        items: QWEN3_ASR_CORE_LANGS,
      },
      {
        title: '支持的 22 种中文方言',
        type: 'tags',
        items: QWEN3_ASR_DIALECTS,
      },
    ],
    sampleResponse: {
      model: 'qwen3_asr',
      language: 'Chinese',
      requested_language: 'auto',
      text: '欢迎使用云端多模态模型网关，识别文本与字幕均已持久化归档。',
      with_timestamps: true,
      segments: [{ start_time: 0.12, end_time: 4.1, text: '欢迎使用云端多模态模型网关，识别文本与字幕均已持久化归档。' }],
      elapsed_sec: 1.85,
    },
  },

  qwen3_aligner: {
    id: 'qwen3_aligner',
    stageKind: 'audio',
    shortName: 'Qwen3-Aligner',
    railName: 'Aligner',
    vendor: 'Alibaba Qwen',
    tag: '强制对齐',
    logo: '/logos/qwen.svg',
    repo: 'Qwen/Qwen3-ForcedAligner-0.6B',
    endpoint: '/api/v1/qwen3-aligner/alignments',
    actionLabel: '开始对齐',
    contentTypeHint: 'JSON / Multipart',
    respModeHint: 'json | srt | vtt',
    summary: '针对已知台词或歌词进行毫秒级音文强制对齐，严守原词绝不重跑 ASR 改写，严格支持官方 11 语言。',
    emptyHint: '选择音视频并在下方粘贴已知台词或歌词原文，输出毫秒级词/字时间轴与 SRT/VTT 字幕。',
    starters: [
      {
        title: '示例台词文本',
        text: '星光落进安静的海港，清晨的灯塔指引远航的船只归家。',
      },
    ],
    defaults: {
      text: '',
      language: 'Chinese',
      granularity: 'word',
      response_format: 'json',
      sync: false,
    },
    primaryControls: [
      {
        key: 'language',
        label: '对齐语言 (官方 11 语种)',
        kind: 'select',
        options: QWEN3_ALIGNER_LANGS.map((l) => ({ value: l, label: l })),
      },
      {
        key: 'granularity',
        label: '时间轴对齐粒度',
        kind: 'chips',
        options: [
          { value: 'word', label: '词级单元 (word)' },
          { value: 'char', label: '逐字细分 (char)' },
        ],
      },
      {
        key: 'response_format',
        label: '返回格式',
        kind: 'chips',
        options: [
          { value: 'json', label: 'JSON 全量' },
          { value: 'srt', label: 'SRT 字幕' },
          { value: 'vtt', label: 'VTT 字幕' },
        ],
      },
    ],
    secondaryControls: [
      {
        key: 'sync',
        label: '同步阻塞等待响应',
        kind: 'switch',
        hint: 'Web 控制台推荐保持关闭走 202 异步队列',
      },
    ],
    reqParams: [
      ['audio / file', '主要', 'url|b64|file', '必填', '音视频输入（multipart 传 file）'],
      ['text', '主要', 'string', '必填', '已知台词或歌词原文（1..20000 字符，绝不改写原词）'],
      ['language', '主要', 'enum', 'Chinese', '严格校验官方 11 种支持语言'],
      ['granularity', '主要', 'enum', 'word', 'word | char'],
      ['response_format', '主要', 'enum', 'json', 'json | srt | vtt'],
      ['sync', '次要', 'bool', 'true', 'REST 默认 true；Web 默认 false'],
    ],
    respParams: [
      ['alignments[] / segments[]', 'array', '毫秒级对齐词条与断句段落（持久落库）'],
      ['srt / vtt', 'string', '完整 SRT 与 WebVTT 字幕文本'],
    ],
    capabilities: [
      {
        title: '官方严格支持的 11 种对齐语言',
        type: 'tags',
        items: QWEN3_ALIGNER_LANGS,
      },
    ],
    sampleResponse: {
      model: 'qwen3_aligner',
      language: 'Chinese',
      granularity: 'word',
      text: '星光落进安静的海港',
      alignments: [
        { text: '星光', start_time: 0.24, end_time: 0.72 },
        { text: '落进', start_time: 0.74, end_time: 1.18 },
      ],
      srt: '1\n00:00:00,240 --> 00:00:02,340\n星光落进安静的海港\n',
      vtt: 'WEBVTT\n\n00:00:00.240 --> 00:00:02.340\n星光落进安静的海港\n',
      elapsed_sec: 0.62,
    },
  },

  bs_roformer: {
    id: 'bs_roformer',
    stageKind: 'audio',
    shortName: 'BS-RoFormer',
    railName: 'RoFormer',
    vendor: 'ByteDance · UVR',
    tag: '人声分离',
    logo: '/logos/bytedance.svg',
    repo: 'BS-RoFormer Viperx-1297',
    endpoint: '/api/v1/bs-roformer/separations',
    actionLabel: '分离音轨',
    contentTypeHint: 'JSON / Multipart',
    respModeHint: '200 同步 / 202 异步',
    summary: 'SDR 12.98 母带级人声与立体声伴奏分离，支持单双轨导出与 MDXC 精调。分离出的音轨请在当前会话及时下载。',
    emptyHint: '选择歌曲或视频文件，分离完成后可直接在舞台在线试听并及时下载纯人声 / 纯伴奏音轨。',
    starters: [],
    defaults: {
      output_format: 'wav',
      output_single_stem: 'both',
      sample_rate: 44100,
      bitrate: '320k',
      normalization_threshold: 0.9,
      amplification_threshold: 0.0,
      use_autocast: true,
      use_soundfile: false,
      invert_using_spec: false,
      overlap: 8,
      segment_size: 256,
      override_model_segment_size: false,
      batch_size: 1,
      pitch_shift: 0,
      sync: false,
    },
    primaryControls: [
      {
        key: 'output_format',
        label: '输出音频格式',
        kind: 'chips',
        options: [
          { value: 'wav', label: 'WAV 无损' },
          { value: 'flac', label: 'FLAC' },
          { value: 'mp3', label: 'MP3' },
          { value: 'm4a', label: 'M4A' },
        ],
      },
      {
        key: 'output_single_stem',
        label: '导出音轨模式',
        kind: 'chips',
        options: [
          { value: 'both', label: '人声 + 伴奏双轨' },
          { value: 'Vocals', label: '仅人声' },
          { value: 'Instrumental', label: '仅伴奏' },
        ],
      },
    ],
    secondaryControls: [
      {
        key: 'sample_rate',
        label: '输出采样率',
        kind: 'slider',
        min: 8000,
        max: 192000,
        step: 100,
        unit: 'Hz',
        hint: '常用 44100 Hz (CD) / 48000 Hz (影视)，支持 8000..192000 Hz',
      },
      {
        key: 'bitrate',
        label: '有损编码比特率 (MP3/M4A)',
        kind: 'chips',
        options: [
          { value: '128k', label: '128k' },
          { value: '192k', label: '192k' },
          { value: '256k', label: '256k' },
          { value: '320k', label: '320k' },
        ],
      },
      {
        key: 'overlap',
        label: 'MDXC 切片重叠次数 (Overlap)',
        kind: 'slider',
        min: 2,
        max: 50,
        step: 1,
        hint: '数值越大分离越细腻，耗时成比例增加',
      },
      {
        key: 'segment_size',
        label: 'MDXC 切片尺寸 (Segment Size)',
        kind: 'slider',
        min: 32,
        max: 1024,
        step: 32,
      },
      {
        key: 'override_model_segment_size',
        label: '强制覆盖模型 YAML 切片尺寸',
        kind: 'switch',
      },
      {
        key: 'batch_size',
        label: '单次推理批大小 (Batch Size)',
        kind: 'slider',
        min: 1,
        max: 16,
        step: 1,
      },
      {
        key: 'pitch_shift',
        label: '分离前移调半音 (Pitch Shift)',
        kind: 'slider',
        min: -12,
        max: 12,
        step: 1,
      },
      {
        key: 'normalization_threshold',
        label: '峰值归一化阈值',
        kind: 'slider',
        min: 0.1,
        max: 1.0,
        step: 0.05,
      },
      {
        key: 'amplification_threshold',
        label: '低音量增益阈值',
        kind: 'slider',
        min: 0.0,
        max: 1.0,
        step: 0.05,
      },
      {
        key: 'use_autocast',
        label: '启用 GPU Autocast 混合精度加速',
        kind: 'switch',
      },
      {
        key: 'use_soundfile',
        label: '启用 SoundFile 流式写盘防长音频 OOM',
        kind: 'switch',
      },
      {
        key: 'invert_using_spec',
        label: '采用频谱反相推导伴奏轨',
        kind: 'switch',
      },
      {
        key: 'sync',
        label: '同步阻塞等待响应',
        kind: 'switch',
        hint: '长音频推荐保持关闭走 202 异步队列',
      },
    ],
    reqParams: [
      ['audio / file', '主要', 'url|b64|file', '必填', '音视频输入（multipart 传 file）'],
      ['output_format', '主要', 'enum', 'wav', 'wav | flac | mp3 | m4a'],
      ['output_single_stem', '主要', 'enum?', 'null', 'null（双轨）| Vocals | Instrumental'],
      ['sample_rate / bitrate', '次要', 'int / string', '44100 / 320k', '采样率与比特率'],
      ['normalization_threshold / amplification_threshold', '次要', 'float', '0.9 / 0.0', '归一化与增益阈值'],
      ['use_autocast / use_soundfile / invert_using_spec', '次要', 'bool', 'true/false/false', '底层性能与反相开关'],
      ['mdxc_params', '次要', 'object', '{overlap:8,...}', 'overlap / segment_size / batch_size / pitch_shift'],
      ['sync', '次要', 'bool', 'false', '是否同步等待返回'],
    ],
    respParams: [
      ['stems[]', 'array', '分离音轨元数据 [{stem, filename, url, format}]（音频流不入库，当前会话即时下载）'],
      ['sample_rate / elapsed_sec', 'number', '输出采样率与耗时'],
    ],
    capabilities: [
      {
        title: '临时媒体与持久化说明',
        type: 'notes',
        items: [
          '分离出的 WAV/FLAC/MP3/M4A 音频文件仅保存在当前算力实例磁盘供在线试听与立即下载，不写入 PostgreSQL 数据库。',
        ],
      },
    ],
    sampleResponse: {
      model: 'bs_roformer',
      output_format: 'wav',
      sample_rate: 44100,
      stems: [
        {
          stem: 'Vocals',
          filename: 'roformer_9c21ab_vocals_0.wav',
          url: 'https://your-gateway/api/v1/files/roformer_9c21ab_vocals_0.wav?exp=...&sig=...',
          format: 'wav',
        },
        {
          stem: 'Instrumental',
          filename: 'roformer_9c21ab_instrumental_1.wav',
          url: 'https://your-gateway/api/v1/files/roformer_9c21ab_instrumental_1.wav?exp=...&sig=...',
          format: 'wav',
        },
      ],
      elapsed_sec: 14.3,
    },
  },
}

export interface WorkspaceMediaBag {
  firstFrame?: LocalMediaEntry | null
  lastFrame?: LocalMediaEntry | null
  referenceImages: LocalMediaEntry[]
  audioEntry?: LocalMediaEntry | null
  audioUrlInput: string
}

export interface BuiltSubmission {
  payload: Record<string, unknown>
  formData: FormData | null
  fileHints: Array<{ field: string; filename: string }>
  isAsync: boolean
}

export function parseGlossaryText(raw: string): Record<string, string> | undefined {
  const lines = raw
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean)
  if (!lines.length) return undefined
  const out: Record<string, string> = {}
  for (const line of lines) {
    const idx = line.includes('=') ? line.indexOf('=') : line.indexOf(':')
    if (idx > 0) {
      const k = line.slice(0, idx).trim()
      const v = line.slice(idx + 1).trim()
      if (k && v) out[k] = v
    }
  }
  return Object.keys(out).length ? out : undefined
}

export function buildInferenceSubmission(
  modelId: ModelId,
  form: Record<string, unknown>,
  media: WorkspaceMediaBag,
): BuiltSubmission {
  const payload: Record<string, unknown> = {}
  const fileHints: Array<{ field: string; filename: string }> = []
  let hasBinaryFile = false

  if (modelId === 'minimax_h3') {
    payload.prompt = String(form.prompt || '').trim()
    if (form.custom_size) {
      const [w, h] = resolveMiniMaxSize(
        String(form.aspect_ratio || '16:9'),
        String(form.resolution || '480p'),
        true,
        Number(form.width || 864),
        Number(form.height || 480),
      )
      payload.width = w
      payload.height = h
    } else {
      payload.aspect_ratio = form.aspect_ratio || '16:9'
      payload.resolution = form.resolution || '480p'
    }
    const rawFl = String(form.frame_length ?? '').trim()
    if (rawFl !== '') {
      payload.frame_length = Number(rawFl)
    } else {
      payload.duration_sec = Number(form.duration_sec ?? 5.0)
    }
    payload.fps = Number(form.fps ?? 24)
    payload.use_turbo_lora = Boolean(form.use_turbo_lora)
    payload.lora_strength = Number(form.lora_strength ?? 1.0)
    const rawSteps = String(form.steps ?? '').trim()
    if (rawSteps !== '') payload.steps = Number(rawSteps)
    payload.sampler_name = form.sampler_name || 'res_multistep'
    payload.scheduler = form.scheduler || 'simple'
    payload.denoise = Number(form.denoise ?? 1.0)
    const rawSeed = String(form.seed ?? '').trim()
    if (rawSeed !== '') payload.seed = Number(rawSeed)
    payload.enable_audio = Boolean(form.enable_audio)
    payload.output_format = form.output_format || 'mp4'
    const isH3Sync = Boolean(form.sync)
    payload.sync = isH3Sync

    if (media.firstFrame?.file) {
      hasBinaryFile = true
      fileHints.push({ field: 'first_frame_file', filename: media.firstFrame.name })
    } else if (media.firstFrame?.urlRef) {
      payload.first_frame = media.firstFrame.urlRef
    }
    if (media.lastFrame?.file) {
      hasBinaryFile = true
      fileHints.push({ field: 'last_frame_file', filename: media.lastFrame.name })
    } else if (media.lastFrame?.urlRef) {
      payload.last_frame = media.lastFrame.urlRef
    }

    let fd: FormData | null = null
    if (hasBinaryFile) {
      fd = new FormData()
      for (const [k, v] of Object.entries(payload)) {
        if (v !== undefined && v !== null) fd.append(k, String(v))
      }
      if (media.firstFrame?.file) fd.append('first_frame_file', media.firstFrame.file, media.firstFrame.name)
      if (media.lastFrame?.file) fd.append('last_frame_file', media.lastFrame.file, media.lastFrame.name)
    }
    return { payload, formData: fd, fileHints, isAsync: !isH3Sync }
  }

  if (modelId === 'flux3_klein') {
    payload.prompt = String(form.prompt || '').trim()
    if (form.custom_size) {
      const [w, h] = resolveFlux3Size(
        String(form.aspect_ratio || '1:1'),
        String(form.resolution || '1K'),
        true,
        Number(form.width || 1024),
        Number(form.height || 1024),
      )
      payload.width = w
      payload.height = h
    } else {
      payload.aspect_ratio = form.aspect_ratio || '1:1'
      payload.resolution = form.resolution || '1K'
    }
    payload.num_images = Number(form.num_images ?? 1)
    payload.output_format = form.output_format || 'png'
    payload.num_inference_steps = Number(form.num_inference_steps ?? 16)
    payload.max_sequence_length = Number(form.max_sequence_length ?? 512)
    payload.output_quality = Number(form.output_quality ?? 95)
    const rawSeed = String(form.seed ?? '').trim()
    if (rawSeed !== '') payload.seed = Number(rawSeed)

    const boxesRaw = String(form.layout_boxes_raw ?? '').trim()
    if (boxesRaw) {
      payload.layout_boxes = JSON.parse(boxesRaw)
    }

    const urlRefs: string[] = []
    for (const item of media.referenceImages) {
      if (item.file) {
        hasBinaryFile = true
        fileHints.push({ field: 'reference_files', filename: item.name })
      } else if (item.urlRef) {
        urlRefs.push(item.urlRef)
      }
    }
    if (urlRefs.length) payload.reference_images = urlRefs
    const isSync = Boolean(form.sync)
    payload.sync = isSync

    let fd: FormData | null = null
    if (hasBinaryFile) {
      fd = new FormData()
      for (const [k, v] of Object.entries(payload)) {
        if (v === undefined || v === null) continue
        fd.append(k, typeof v === 'object' ? JSON.stringify(v) : String(v))
      }
      for (const item of media.referenceImages) {
        if (item.file) fd.append('reference_files', item.file, item.name)
      }
    }
    return { payload, formData: fd, fileHints, isAsync: !isSync }
  }

  if (modelId === 'hy_mt3') {
    const rawText = String(form.text || '')
    if (form.batch_mode) {
      payload.texts = rawText.split(/\r?\n/)
    } else {
      payload.text = rawText
    }
    if (form.source_lang) payload.source_lang = form.source_lang
    payload.target_lang = form.target_lang || 'Chinese'
    payload.format_type = form.format_type || 'plain'
    const glossary = parseGlossaryText(String(form.glossary_raw || ''))
    if (glossary) payload.glossary = glossary
    const ctx = String(form.context || '').trim()
    if (ctx) payload.context = ctx
    payload.temperature = Number(form.temperature ?? 0.2)
    payload.top_p = Number(form.top_p ?? 0.6)
    payload.top_k = Number(form.top_k ?? 20)
    payload.repetition_penalty = Number(form.repetition_penalty ?? 1.05)
    payload.max_new_tokens = Number(form.max_new_tokens ?? 1024)
    const isSync = Boolean(form.sync)
    payload.sync = isSync
    return { payload, formData: null, fileHints: [], isAsync: !isSync }
  }

  if (modelId === 'qwen3_asr') {
    payload.language = form.language || 'auto'
    payload.response_format = form.response_format || 'json'
    payload.with_timestamps = Boolean(form.with_timestamps)
    const ctx = String(form.context || '').trim()
    if (ctx) payload.context = ctx
    payload.max_new_tokens = Number(form.max_new_tokens ?? 1024)
    payload.max_inference_batch_size = Number(form.max_inference_batch_size ?? 32)
    const isSync = Boolean(form.sync)
    payload.sync = isSync

    if (media.audioEntry?.file) {
      hasBinaryFile = true
      fileHints.push({ field: 'file', filename: media.audioEntry.name })
    } else if (media.audioEntry?.urlRef) {
      payload.audio = media.audioEntry.urlRef
    } else if (media.audioUrlInput.trim()) {
      payload.audio = media.audioUrlInput.trim()
    }

    let fd: FormData | null = null
    if (hasBinaryFile && media.audioEntry?.file) {
      fd = new FormData()
      for (const [k, v] of Object.entries(payload)) {
        if (v !== undefined && v !== null) fd.append(k, String(v))
      }
      fd.append('file', media.audioEntry.file, media.audioEntry.name)
    }
    return { payload, formData: fd, fileHints, isAsync: !isSync }
  }

  if (modelId === 'qwen3_aligner') {
    payload.text = String(form.text || '').trim()
    payload.language = form.language || 'Chinese'
    payload.granularity = form.granularity || 'word'
    payload.response_format = form.response_format || 'json'
    const isSync = Boolean(form.sync)
    payload.sync = isSync

    if (media.audioEntry?.file) {
      hasBinaryFile = true
      fileHints.push({ field: 'file', filename: media.audioEntry.name })
    } else if (media.audioEntry?.urlRef) {
      payload.audio = media.audioEntry.urlRef
    } else if (media.audioUrlInput.trim()) {
      payload.audio = media.audioUrlInput.trim()
    }

    let fd: FormData | null = null
    if (hasBinaryFile && media.audioEntry?.file) {
      fd = new FormData()
      for (const [k, v] of Object.entries(payload)) {
        if (v !== undefined && v !== null) fd.append(k, String(v))
      }
      fd.append('file', media.audioEntry.file, media.audioEntry.name)
    }
    return { payload, formData: fd, fileHints, isAsync: !isSync }
  }

  // bs_roformer
  payload.output_format = form.output_format || 'wav'
  if (form.output_single_stem && form.output_single_stem !== 'both') {
    payload.output_single_stem = form.output_single_stem
  }
  payload.sample_rate = Number(form.sample_rate ?? 44100)
  payload.bitrate = String(form.bitrate || '320k')
  payload.normalization_threshold = Number(form.normalization_threshold ?? 0.9)
  payload.amplification_threshold = Number(form.amplification_threshold ?? 0.0)
  payload.use_autocast = Boolean(form.use_autocast)
  payload.use_soundfile = Boolean(form.use_soundfile)
  payload.invert_using_spec = Boolean(form.invert_using_spec)
  payload.mdxc_params = {
    overlap: Number(form.overlap ?? 8),
    segment_size: Number(form.segment_size ?? 256),
    override_model_segment_size: Boolean(form.override_model_segment_size),
    batch_size: Number(form.batch_size ?? 1),
    pitch_shift: Number(form.pitch_shift ?? 0),
  }
  const isSync = Boolean(form.sync)
  payload.sync = isSync

  if (media.audioEntry?.file) {
    hasBinaryFile = true
    fileHints.push({ field: 'file', filename: media.audioEntry.name })
  } else if (media.audioEntry?.urlRef) {
    payload.audio = media.audioEntry.urlRef
  } else if (media.audioUrlInput.trim()) {
    payload.audio = media.audioUrlInput.trim()
  }

  let fd: FormData | null = null
  if (hasBinaryFile && media.audioEntry?.file) {
    fd = new FormData()
    for (const [k, v] of Object.entries(payload)) {
      if (v === undefined || v === null) continue
      fd.append(k, typeof v === 'object' ? JSON.stringify(v) : String(v))
    }
    fd.append('file', media.audioEntry.file, media.audioEntry.name)
  }
  return { payload, formData: fd, fileHints, isAsync: !isSync }
}

function toPyLiteral(val: unknown, indent = 0): string {
  const pad = '  '.repeat(indent)
  const padIn = '  '.repeat(indent + 1)
  if (val === null || val === undefined) return 'None'
  if (typeof val === 'boolean') return val ? 'True' : 'False'
  if (typeof val === 'number') return String(val)
  if (typeof val === 'string') return JSON.stringify(val)
  if (Array.isArray(val)) {
    if (!val.length) return '[]'
    return `[\n${val.map((v) => `${padIn}${toPyLiteral(v, indent + 1)}`).join(',\n')}\n${pad}]`
  }
  if (typeof val === 'object') {
    const entries = Object.entries(val as Record<string, unknown>).filter(([, v]) => v !== undefined)
    if (!entries.length) return '{}'
    return `{\n${entries.map(([k, v]) => `${padIn}${JSON.stringify(k)}: ${toPyLiteral(v, indent + 1)}`).join(',\n')}\n${pad}}`
  }
  return JSON.stringify(val)
}

function escapeShellSingle(str: string): string {
  return String(str).replace(/'/g, `'\\''`)
}

export function generateCodeSnippet(opts: {
  modelId: ModelId
  origin: string
  apiKey: string
  lang: 'curl' | 'python' | 'typescript'
  payload: Record<string, unknown>
  files: Array<{ field: string; filename: string }>
  isAsync: boolean
}): string {
  const spec = MODEL_SPECS[opts.modelId]
  const url = `${opts.origin}${spec.endpoint}`
  const key = opts.apiKey || 'YOUR_API_KEY'
  const hasFiles = opts.files.length > 0

  if (opts.lang === 'curl') {
    if (hasFiles) {
      const lines = [
        `curl -X POST '${url}' \\`,
        `  -H 'X-API-Key: ${escapeShellSingle(key)}' \\`,
      ]
      for (const f of opts.files) {
        lines.push(`  -F '${f.field}=@${f.filename || 'sample.bin'}' \\`)
      }
      for (const [k, v] of Object.entries(opts.payload)) {
        if (v === undefined || v === null || v === '') continue
        const valStr = typeof v === 'object' ? JSON.stringify(v) : String(v)
        lines.push(`  -F '${k}=${escapeShellSingle(valStr)}' \\`)
      }
      lines[lines.length - 1] = lines[lines.length - 1].replace(/ \\$/, '')
      if (opts.isAsync) {
        lines.push('', '# 轮询异步任务结果', `curl '${opts.origin}/api/v1/tasks/<TASK_ID>' -H 'X-API-Key: ${escapeShellSingle(key)}'`)
      }
      return lines.join('\n')
    }
    const out = [
      `curl -X POST '${url}' \\`,
      `  -H 'Content-Type: application/json' \\`,
      `  -H 'X-API-Key: ${escapeShellSingle(key)}' \\`,
      `  -d '${escapeShellSingle(JSON.stringify(opts.payload, null, 2))}'`,
    ]
    if (opts.isAsync) {
      out.push('', '# 轮询异步任务结果', `curl '${opts.origin}/api/v1/tasks/<TASK_ID>' -H 'X-API-Key: ${escapeShellSingle(key)}'`)
    }
    return out.join('\n')
  }

  if (opts.lang === 'python') {
    const lines = [
      'import time',
      'import requests',
      '',
      `BASE_URL = ${JSON.stringify(opts.origin)}`,
      `HEADERS = {"X-API-Key": ${JSON.stringify(key)}}`,
      '',
    ]
    if (hasFiles) {
      const filePairs = opts.files
        .map((f) => `  (${JSON.stringify(f.field)}, open(${JSON.stringify(f.filename || 'sample.bin')}, "rb"))`)
        .join(',\n')
      const dataMap: Record<string, string> = {}
      for (const [k, v] of Object.entries(opts.payload)) {
        if (v === undefined || v === null || v === '') continue
        dataMap[k] = typeof v === 'object' ? JSON.stringify(v) : String(v)
      }
      lines.push(
        `files = [\n${filePairs}\n]`,
        `data = ${toPyLiteral(dataMap)}`,
        `resp = requests.post(f"{BASE_URL}${spec.endpoint}", headers=HEADERS, files=files, data=data)`,
      )
    } else {
      lines.push(
        `payload = ${toPyLiteral(opts.payload)}`,
        `resp = requests.post(f"{BASE_URL}${spec.endpoint}", headers=HEADERS, json=payload)`,
      )
    }
    lines.push('resp.raise_for_status()')
    if (opts.isAsync) {
      lines.push(
        'task_id = resp.json()["task_id"]',
        'while True:',
        '    poll = requests.get(f"{BASE_URL}/api/v1/tasks/{task_id}", headers=HEADERS).json()',
        '    if poll["status"] in ("succeeded", "failed", "cancelled"):',
        '        print(poll)',
        '        break',
        '    time.sleep(2)',
      )
    } else {
      lines.push('print(resp.text if resp.headers.get("content-type", "").startswith("text/") else resp.json())')
    }
    return lines.join('\n')
  }

  const lines = [
    `const BASE_URL = ${JSON.stringify(opts.origin)};`,
    `const API_KEY = ${JSON.stringify(key)};`,
    '',
  ]
  if (hasFiles) {
    lines.push('const form = new FormData();')
    for (const f of opts.files) {
      lines.push(`form.append(${JSON.stringify(f.field)}, fileBlob, ${JSON.stringify(f.filename || 'sample.bin')});`)
    }
    for (const [k, v] of Object.entries(opts.payload)) {
      if (v === undefined || v === null || v === '') continue
      const valStr = typeof v === 'object' ? JSON.stringify(v) : String(v)
      lines.push(`form.append(${JSON.stringify(k)}, ${JSON.stringify(valStr)});`)
    }
    lines.push(
      '',
      `const res = await fetch(\`\${BASE_URL}${spec.endpoint}\`, {`,
      '  method: "POST",',
      '  headers: { "X-API-Key": API_KEY },',
      '  body: form,',
      '});',
    )
  } else {
    lines.push(
      `const payload = ${JSON.stringify(opts.payload, null, 2)};`,
      '',
      `const res = await fetch(\`\${BASE_URL}${spec.endpoint}\`, {`,
      '  method: "POST",',
      '  headers: { "Content-Type": "application/json", "X-API-Key": API_KEY },',
      '  body: JSON.stringify(payload),',
      '});',
    )
  }
  if (opts.isAsync) {
    lines.push(
      'const { task_id } = await res.json();',
      'for (;;) {',
      '  const poll = await fetch(`${BASE_URL}/api/v1/tasks/${task_id}`, {',
      '    headers: { "X-API-Key": API_KEY },',
      '  }).then((r) => r.json());',
      '  if (["succeeded", "failed", "cancelled"].includes(poll.status)) {',
      '    console.log(poll);',
      '    break;',
      '  }',
      '  await new Promise((r) => setTimeout(r, 2000));',
      '}',
    )
  } else {
    lines.push('console.log(await res.json());')
  }
  return lines.join('\n')
}

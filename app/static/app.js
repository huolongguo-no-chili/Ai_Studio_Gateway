/* AI Studio Gateway Google Gemini 风格控制台交互逻辑 */

(() => {
  const {
    MODELS,
    MODEL_ORDER,
    MINIMAX_ASPECT_RATIOS,
    MINIMAX_RESOLUTIONS,
    FLUX3_ASPECT_RATIOS,
    FLUX3_RESOLUTIONS,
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
  } = window.GATEWAY_SPECS;

  const STORAGE_KEY = "aistudio_gateway_api_key";

  const RATIO_BOX_STYLE = {
    "16:9": "width:22px;height:13px",
    "9:16": "width:13px;height:22px",
    "1:1": "width:17px;height:17px",
    "4:3": "width:20px;height:15px",
    "3:4": "width:15px;height:20px",
    "21:9": "width:24px;height:11px",
  };

  function defaultFormState() {
    return {
      minimax_h3: {
        prompt: "",
        aspect_ratio: "16:9",
        resolution: "480p",
        customSize: false,
        width: 864,
        height: 480,
        lengthMode: "duration",
        duration_sec: 5.0,
        frame_length: 124,
        fps: 24,
        use_turbo_lora: true,
        lora_strength: 1.0,
        steps: "",
        sampler_name: "res_multistep",
        scheduler: "simple",
        denoise: 1.0,
        seed: "",
        enable_audio: true,
        output_format: "mp4",
        first_frame: { mode: "file", url: "", base64: "", file: null, previewUrl: "" },
        last_frame: { mode: "file", url: "", base64: "", file: null, previewUrl: "" },
      },
      flux3_klein: {
        prompt: "",
        aspect_ratio: "1:1",
        resolution: "1K",
        customSize: false,
        width: 1024,
        height: 1024,
        num_inference_steps: 16,
        max_sequence_length: 512,
        num_images: 1,
        seed: "",
        output_format: "png",
        output_quality: 95,
        sync: false,
        refs: [],
        layout_boxes: [],
      },
      hy_mt3: {
        batchMode: false,
        text: "",
        textsRaw: "Scene 1: Rain falls over the quiet harbor.\nScene 2: The lighthouse beam sweeps across the waves.",
        source_lang: "",
        target_lang: "Chinese",
        format_type: "plain",
        context: "",
        glossary: [],
        temperature: 0.2,
        top_p: 0.6,
        top_k: 20,
        repetition_penalty: 1.05,
        max_new_tokens: 1024,
        sync: false,
      },
      qwen3_asr: {
        audio: { mode: "file", url: "", base64: "", file: null, previewUrl: "" },
        language: "auto",
        context: "",
        with_timestamps: false,
        max_new_tokens: 1024,
        max_inference_batch_size: 32,
        response_format: "json",
        sync: false,
      },
      qwen3_aligner: {
        audio: { mode: "file", url: "", base64: "", file: null, previewUrl: "" },
        text: "",
        language: "Chinese",
        granularity: "word",
        response_format: "json",
        sync: false,
      },
      bs_roformer: {
        audio: { mode: "file", url: "", base64: "", file: null, previewUrl: "" },
        output_format: "wav",
        bitrate: "320k",
        sample_rate: 44100,
        output_single_stem: "",
        normalization_threshold: 0.9,
        amplification_threshold: 0.0,
        invert_using_spec: false,
        use_autocast: true,
        use_soundfile: false,
        segment_size: 256,
        override_model_segment_size: false,
        overlap: 8,
        batch_size: 1,
        pitch_shift: 0,
        sync: false,
      },
    };
  }

  const appState = {
    origin: window.location.origin.startsWith("http")
      ? window.location.origin
      : "http://127.0.0.1:8765",
    apiKey: "",
    route: "overview",
    outTab: "result",
    settingsOpen: true,
    codeLang: "curl",
    taskFilter: "",
    health: null,
    modelsMeta: {},
    tasksList: [],
    resourceOp: null,
    diskOps: {},
    lastNotifiedOpId: null,
    lastNotifiedDiskSync: {},
    opPollTimer: null,
    taskListPollTimer: null,
    statusInFlight: false,
    statusRequest: 0,
    modelsObservedAt: 0,
    modalTaskId: null,
    modalPollTimer: null,
    modalTaskData: null,
    forms: defaultFormState(),
    runs: {},
    pendingSubmissions: {},
    runsById: new Map(),
  };

  const $ = (id) => document.getElementById(id);

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function fmtSize(bytes) {
    if (!bytes && bytes !== 0) return "";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function setMediaFile(obj, file) {
    if (obj.previewUrl) {
      try { URL.revokeObjectURL(obj.previewUrl); } catch {}
      obj.previewUrl = "";
    }
    obj.file = file || null;
    if (file && file.type && (file.type.startsWith("image/") || file.type.startsWith("audio/"))) {
      try { obj.previewUrl = URL.createObjectURL(file); } catch {}
    }
  }

  function clearMediaAll(obj) {
    setMediaFile(obj, null);
    obj.url = "";
    obj.base64 = "";
  }

  function toast(msg, kind = "") {
    const box = $("toastContainer");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => { if (el.parentNode) el.parentNode.removeChild(el); }, 3000);
  }

  async function copyText(str) {
    try {
      await navigator.clipboard.writeText(str);
      toast("已复制到剪贴板", "ok");
    } catch {
      const ta = document.createElement("textarea");
      ta.value = str;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
      toast("已复制到剪贴板", "ok");
    }
  }

  function downloadTextFile(filename, content) {
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  function fmtDuration(sec) {
    const s = Math.max(0, Math.floor(sec));
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }

  function fmtTime(ts) {
    return ts ? new Date(ts * 1000).toLocaleTimeString([], { hour12: false }) : "--";
  }

  function fmtEta(sec) {
    if (sec === null || sec === undefined || !Number.isFinite(Number(sec))) return "";
    const s = Math.max(0, Math.round(Number(sec)));
    if (s < 60) return `${s}s`;
    const m = Math.floor(s / 60);
    const rem = s % 60;
    return `${m}m${rem > 0 ? ` ${rem}s` : ""}`;
  }

  function statusMeta(st) {
    if (st === "succeeded") return { label: "已完成", cls: "ok" };
    if (st === "failed") return { label: "失败", cls: "err" };
    if (st === "cancelled") return { label: "已取消", cls: "cancelled" };
    if (st === "running") return { label: "运行中", cls: "warn" };
    if (st === "queued") return { label: "排队中", cls: "warn" };
    return { label: st || "未知", cls: "" };
  }

  function resolveMediaUrl(url) {
    if (!url) return "";
    const s = String(url).trim();
    if (/^https?:\/\//i.test(s) || s.startsWith("data:") || s.startsWith("blob:")) return s;
    return `${appState.origin}${s.startsWith("/") ? s : `/${s}`}`;
  }

  /* 安全 JSON 语法高亮（先整体 esc 防 XSS，再对标准 JSON token 着色） */
  function highlightJson(value) {
    let raw = "";
    try {
      raw = typeof value === "string" ? value : JSON.stringify(value ?? {}, null, 2);
    } catch {
      raw = String(value ?? "");
    }
    const escaped = esc(raw);
    return escaped.replace(
      /(&quot;(?:\\u[a-fA-F0-9]{4}|\\[^u]|[^\\&]|&(?!quot;))*&quot;(\s*:)?|\b(?:true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g,
      (match) => {
        if (match.startsWith("&quot;")) {
          if (match.endsWith(":")) {
            return `<span class="jk">${match.slice(0, -1)}</span><span class="jp">:</span>`;
          }
          return `<span class="js">${match}</span>`;
        }
        if (match === "true" || match === "false") return `<span class="jb">${match}</span>`;
        if (match === "null") return `<span class="jl">${match}</span>`;
        return `<span class="jn">${match}</span>`;
      },
    );
  }

  /* Markdown 规范 JSON 代码块（带 ```json 标识栏、折叠开关与一键复制） */
  function renderMarkdownJsonBox(title, data, opts = {}) {
    const collapsed = Boolean(opts.collapsed);
    let rawJson = "{}";
    try {
      rawJson = typeof data === "string" ? data : JSON.stringify(data ?? {}, null, 2);
    } catch {
      rawJson = String(data ?? "");
    }
    const lineCount = rawJson ? rawJson.split("\n").length : 0;
    const keyCount = data && typeof data === "object" && !Array.isArray(data) ? Object.keys(data).length : null;
    const subText = opts.sub || (keyCount !== null ? `${keyCount} 字段 · ${lineCount} 行` : `${lineCount} 行`);
    return `
      <div class="md-code-block" data-md-json-box>
        <div class="md-code-head">
          <div class="md-code-head-left">
            <span class="md-lang-pill">json</span>
            <span class="md-code-title">${esc(title)}</span>
            <span class="md-code-sub">${esc(subText)}</span>
          </div>
          <div class="row-inline">
            ${opts.collapsible ? `<button type="button" class="code-copy-btn" data-md-toggle>${collapsed ? "展开" : "收起"}</button>` : ""}
            <button type="button" class="code-copy-btn" data-md-copy>复制 JSON</button>
          </div>
        </div>
        <pre class="md-code-pre${collapsed ? " collapsed" : ""}">${highlightJson(rawJson)}</pre>
      </div>
    `;
  }

  function bindMarkdownCodeBlocks(container) {
    if (!container) return;
    container.querySelectorAll("[data-md-json-box]").forEach((box) => {
      const pre = box.querySelector(".md-code-pre");
      const copyBtn = box.querySelector("[data-md-copy]");
      const toggleBtn = box.querySelector("[data-md-toggle]");
      if (copyBtn && pre) {
        copyBtn.addEventListener("click", () => copyText(pre.textContent || ""));
      }
      if (toggleBtn && pre) {
        toggleBtn.addEventListener("click", () => {
          const isCollapsed = pre.classList.toggle("collapsed");
          toggleBtn.textContent = isCollapsed ? "展开" : "收起";
        });
      }
    });
  }

  function authHeaders(extra = {}) {
    const h = { ...extra };
    if (appState.apiKey) h["X-API-Key"] = appState.apiKey;
    return h;
  }

  async function parseErrorResponse(resp) {
    const txt = await resp.text();
    try {
      const obj = JSON.parse(txt);
      if (obj && obj.error && obj.error.message) {
        const details = obj.error.details ? `\n${JSON.stringify(obj.error.details, null, 2)}` : "";
        return `[${obj.error.code || resp.status}] ${obj.error.message}${details}`;
      }
      if (obj && obj.detail) return String(obj.detail);
    } catch {}
    return `HTTP ${resp.status}: ${txt.slice(0, 400)}`;
  }

  function align32(v) { return Math.max(256, Math.min(1920, Math.floor(Number(v || 256) / 32) * 32)); }
  function align16(v) { return Math.max(256, Math.min(4096, Math.floor(Number(v || 256) / 16) * 16)); }
  function align17k5(frames) {
    const clamped = Math.max(5, Math.min(719, Math.round(Number(frames || 5))));
    const rem = (clamped - 5) % 17;
    const aligned = rem === 0 ? clamped : clamped + (17 - rem);
    return Math.min(719, aligned);
  }
  function parseLayoutBoxCoords(str) {
    const nums = String(str || "").trim().split(/[,\s]+/).filter(Boolean).map(Number);
    if (nums.length !== 4 || !nums.every((n) => Number.isInteger(n) && n >= 0 && n <= 1000)) return null;
    if (nums[0] > nums[2] || nums[1] > nums[3]) return null;
    return nums;
  }

  function advToggleLabel() {
    return `<span class="adv-toggle-hint"></span>`;
  }

  /* 简洁无箭头加号文件图标 */
  function fileAddIconSvg(size = 20) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="12" y1="18" x2="12" y2="12"/><line x1="9" y1="15" x2="15" y2="15"/></svg>`;
  }

  function audioIconSvg() {
    return `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>`;
  }

  function renderSelectOptions(list, current) {
    return list
      .map((item) => {
        const val = Array.isArray(item) ? item[0] : item;
        const text = Array.isArray(item) ? item[1] : item;
        return `<option value="${esc(val)}" ${String(current) === String(val) ? "selected" : ""}>${esc(text)}</option>`;
      })
      .join("");
  }

  function renderM3Switch(label, hint, bindKey, checked) {
    return `
      <label class="switch-row">
        <div>
          <div class="field-label">${esc(label)}</div>
          ${hint ? `<div class="field-hint">${esc(hint)}</div>` : ""}
        </div>
        <span class="m3-switch">
          <input type="checkbox" ${checked ? "checked" : ""} data-bind="${bindKey}" data-type="bool" />
          <span class="m3-track"></span>
        </span>
      </label>
    `;
  }

  function renderSliderField(label, bindKey, val, min, max, step, type, hint = "", disabled = false) {
    return `
      <div class="field">
        <div class="field-head">
          <span class="field-label">${esc(label)}</span>
          <span class="field-val" data-slider-val="${bindKey}">${val}</span>
        </div>
        <div class="slider-row">
          <input type="range" min="${min}" max="${max}" step="${step}" value="${val}" data-bind="${bindKey}" data-type="${type}" ${disabled ? "disabled" : ""} />
          <input class="input mono num-compact" type="number" min="${min}" max="${max}" step="${step}" value="${val}" data-bind="${bindKey}" data-type="${type}" ${disabled ? "disabled" : ""} />
        </div>
        ${hint ? `<div class="field-hint">${esc(hint)}</div>` : ""}
      </div>
    `;
  }

  /* 独立清晰度 + 独立画面比例双字段控件 */
  function renderResolutionAndRatioFields(modelId, f, resolutions, ratios, resolvedW, resolvedH, alignStep) {
    const resSubMap = {
      "480p": "极速预览 · 省显存",
      "768p": "官方原生高清",
      "1K": "标准高速出图",
      "2K": "2048px 超清细节",
    };
    const sizeUnitId = modelId === "minimax_h3" ? "h3SizeUnit" : "fluxSizeUnit";
    const sizeTagText = f.customSize ? `自定义 · ${resolvedW} × ${resolvedH}` : `${resolvedW} × ${resolvedH}`;

    return `
      <div class="field">
        <div class="field-head">
          <span class="field-label">清晰度</span>
          <span class="field-val" id="resTierBadge">${f.customSize ? "自定义像素" : esc(f.resolution.toUpperCase())}</span>
        </div>
        <div class="res-tier-grid">
          ${resolutions.map(([code, title]) => `
            <button type="button" class="res-tier-btn ${!f.customSize && f.resolution === code ? "active" : ""}" data-res-pick="${code}">
              <span class="res-tier-title">${esc(title)}</span>
              <span class="res-tier-sub">${esc(resSubMap[code] || "")}</span>
            </button>
          `).join("")}
        </div>
      </div>

      <div class="field">
        <div class="field-head">
          <span class="field-label">画面比例</span>
          <span class="field-val" id="${sizeUnitId}">${esc(sizeTagText)}</span>
        </div>
        <div class="ratio-grid">
          ${ratios.map((ar) => `
            <button type="button" class="ratio-btn ${!f.customSize && f.aspect_ratio === ar ? "active" : ""}" data-ratio-pick="${ar}">
              <span class="ratio-frame" style="${RATIO_BOX_STYLE[ar] || "width:18px;height:14px"}"></span>
              <span class="ratio-label">${esc(ar)}</span>
            </button>
          `).join("")}
        </div>
        <div class="field-hint">清晰度与比例独立组合，自动按 ${alignStep} 倍数映射精确像素。</div>
      </div>
    `;
  }

  /* ================= 鉴权初始化 ================= */
  function initAuth() {
    try { appState.apiKey = localStorage.getItem(STORAGE_KEY) || ""; } catch {}
    $("apiKeyInput").value = appState.apiKey;
  }

  /* ================= 纯净常驻大图标导航栏（无红点噪点） ================= */
  function renderSidebarModels() {
    const container = $("sidebarModels");
    container.innerHTML = MODEL_ORDER.map((id) => {
      const spec = MODELS[id];
      const meta = appState.modelsMeta[id];
      const inVram = Boolean(meta && (meta.in_vram || meta.resident));
      const inRam = Boolean(meta && meta.in_ram);
      const activeClass = appState.route === id ? "active" : "";
      const dotHtml = inVram
        ? `<span class="nav-resident-dot" title="驻留 GPU 显存"></span>`
        : inRam
        ? `<span class="nav-resident-dot ram-only" title="常驻系统内存"></span>`
        : "";
      return `
        <button type="button" class="nav-item ${activeClass}" data-route="${id}" title="${esc(spec.shortName)} · ${esc(spec.vendor)}">
          <span class="nav-pill-icon">
            <img class="vendor-logo" src="${esc(spec.logo)}" alt="${esc(spec.shortName)}" />
            ${dotHtml}
          </span>
          <span class="nav-item-title">${esc(spec.railName)}</span>
        </button>
      `;
    }).join("");

    container.querySelectorAll("[data-route]").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.dataset.route));
    });
  }

  function navigate(route, forceWorkspaceTab = false) {
    appState.route = route;
    document.querySelectorAll(".sidebar .nav-item[data-route]").forEach((el) => {
      el.classList.toggle("active", el.dataset.route === route);
    });
    $("view-overview").classList.toggle("hidden", route !== "overview");
    $("view-tasks").classList.toggle("hidden", route !== "tasks");
    $("view-model").classList.toggle("hidden", route === "overview" || route === "tasks");

    if (route === "overview") refreshAllStatus();
    else if (route === "tasks") refreshTasks();
    else if (MODELS[route]) {
      if (forceWorkspaceTab) setOutputTab("result");
      renderModelWorkspace(route);
      restoreActiveTasks();
    }
  }

  /* ================= 健康与模型状态（防并发重入 + 自动跟踪磁盘拉取与装卸进度） ================= */
  async function refreshAllStatus(showToast = false, forceDiskRefresh = false) {
    if (appState.statusInFlight && !showToast) return;
    appState.statusInFlight = true;
    const requestId = ++appState.statusRequest;
    const t0 = performance.now();
    const qs = forceDiskRefresh ? "?refresh=true" : "";
    try {
      const [hr,mr] = await Promise.allSettled([
        fetch(`${appState.origin}/api/v1/system/health${qs}`, {headers: authHeaders()}),
        fetch(`${appState.origin}/api/v1/system/models${qs}`, {headers: authHeaders()}),
      ]);
      const hRes=hr.value, mRes=mr.value;
      if (requestId !== appState.statusRequest) return;
      if (hRes?.status === 401 || mRes?.status === 401) {
        appState.modelsObservedAt = 0;
        appState.modelsMeta = {};
        appState.health = appState.resourceOp = null;
        appState.diskOps = {};
        renderSidebarModels();
        renderOverview({}, 0);
        if (MODELS[appState.route]) updateWorkspaceStatusBadge(appState.route);
        throw new Error("请在顶部填写有效的管理密钥");
      }
      const [health, data] = await Promise.all([hRes?.ok ? hRes.json() : appState.health, mRes?.ok ? mRes.json() : null]);
      if (requestId !== appState.statusRequest) return;
      if (data) {
        appState.modelsObservedAt = Date.now();
        appState.modelsMeta=Object.fromEntries((data.models || []).map(item=>[item.id,item]));
        renderSidebarModels();
        if (MODELS[appState.route]) updateWorkspaceStatusBadge(appState.route);
      }
      if (!health) throw new Error(hRes?.status===401?"请填写管理密钥":"健康探针暂不可达");
      if (health.boot_id && appState.health?.boot_id && health.boot_id!==appState.health.boot_id) {
        appState.runsById.forEach(clearRunTimers);
        appState.runsById.clear();
        appState.runs={};
        restoreActiveTasks();
      }
      const latency = Math.round(performance.now() - t0);
      appState.health = health;
      appState.resourceOp = health.resource_op || null;
      appState.diskOps = health.disk_ops || {};

      handleResourceOpTransition(appState.resourceOp, Boolean(health.busy), appState.diskOps);
      updateHeaderTelemetry(health);
      renderSidebarModels();
      renderOverview(health, latency);
      if (MODELS[appState.route]) {
        updateWorkspaceStatusBadge(appState.route);
      }
      if (!hRes?.ok || !mRes?.ok) {
        const age = Math.max(0, Math.floor((Date.now() - appState.modelsObservedAt) / 1000));
        $("topStatusLabel").textContent = !mRes?.ok && appState.modelsObservedAt ? "模型状态已过 " + age + " 秒" : "部分状态未更新";
      }
      else if (showToast) toast("节点状态已刷新", "ok");
    } catch (err) {
      if (requestId !== appState.statusRequest) return;
      $("healthDot").className = "dot err";
      $("topStatusLabel").textContent = "节点离线";
      if (showToast) toast(`连接失败: ${err.message}`, "err");
    } finally {
      if (requestId === appState.statusRequest) appState.statusInFlight = false;
    }
  }

  function handleResourceOpTransition(op, isBusy = false, diskOps = {}) {
    const opRunning = Boolean(op && op.op_id && op.status === "running");
    const hasDiskSyncing = Object.values(diskOps || {}).some((d) => d && d.status === "running");

    if (opRunning || isBusy || hasDiskSyncing) {
      ensureResourceOpPolling();
    } else {
      stopResourceOpPolling();
    }

    // 监听磁盘拉取从 running → 终态，及时给出用户通知
    Object.entries(diskOps || {}).forEach(([mid, st]) => {
      if (!st || !st.status) return;
      const prev = appState.lastNotifiedDiskSync[mid];
      if (st.status === "running") {
        appState.lastNotifiedDiskSync[mid] = "running";
      } else if (prev === "running" && ["succeeded", "failed", "cancelled"].includes(st.status)) {
        appState.lastNotifiedDiskSync[mid] = st.status;
        const name = MODELS[mid] ? MODELS[mid].shortName : mid;
        if (st.status === "succeeded") {
          toast(`${name} 已拉取到本地高速磁盘，可点击「入驻内存」`, "ok");
        } else if (st.status === "cancelled") {
          toast(`${name} 已取消拉取（已落盘文件保留，下次可续传）`);
        } else {
          toast(`${name} 拉取到磁盘失败：${st.error || st.message || "请检查磁盘空间与日志"}`, "err");
        }
      }
    });

    if (!op || !op.op_id || opRunning) return;
    if (appState.lastNotifiedOpId !== op.op_id && (op.status === "succeeded" || op.status === "failed")) {
      appState.lastNotifiedOpId = op.op_id;
      if (op.status === "succeeded") {
        toast(op.message || "资源操作已完成", "ok");
      } else {
        toast(`${op.message || "资源操作失败"}：${op.error || "请检查后端日志"}`, "err");
      }
    }
  }

  function ensureResourceOpPolling() {
    if (appState.opPollTimer) return;
    appState.opPollTimer = setInterval(() => {
      if (!document.hidden) refreshAllStatus(false, false);
    }, 2000);
  }

  function stopResourceOpPolling() {
    if (appState.opPollTimer) {
      clearInterval(appState.opPollTimer);
      appState.opPollTimer = null;
    }
  }

  function occupantName(health, id, field = "railName") {
    const name = MODELS[id]?.[field] || id;
    return health.uncertain_models?.includes(id) ? name + "（待复核）" : name;
  }

  function updateHeaderTelemetry(h) {
    $("appVersion").textContent = `v${h.version || "3.0"}`;
    const op = h.resource_op;
    const opRunning = Boolean(op && op.status === "running");
    const runningDiskEntries = Object.entries(h.disk_ops || {}).filter(([, st]) => st && st.status === "running");
    const hasDiskSync = runningDiskEntries.length > 0;
    $("healthDot").className = (h.busy || opRunning || hasDiskSync) ? "dot warn" : "dot ok";

    const vTotal = Number(h.vram_total_gb || 0);
    const vUsed = Number(h.vram_used_gb || 0);
    const rTotal = Number(h.ram_total_gb || 0);
    const rUsed = Number(h.ram_used_gb || 0);
    const vramList = Array.isArray(h.vram_models) && h.vram_models.length
      ? h.vram_models
      : (h.resident_model ? [h.resident_model] : []);
    let resLabel = "";
    if (vramList.length === 1) {
      resLabel = occupantName(h, vramList[0]);
    } else if (vramList.length > 1) {
      const first = occupantName(h, vramList[0]);
      resLabel = `${first} +${vramList.length - 1}`;
    }

    if (opRunning) {
      const sec = Math.floor(Number(op.elapsed_sec || 0));
      const pctText = op.progress_pct != null ? ` ${Math.round(Number(op.progress_pct))}%` : "";
      $("topStatusLabel").innerHTML = `<span class="status-resident-tag">${esc(op.message || "处理中")}${esc(pctText)} (${sec}s)</span>`;
    } else if (h.busy && h.active_model) {
      const actName = MODELS[h.active_model] ? MODELS[h.active_model].railName : h.active_model;
      const detail = h.busy_detail ? ` · ${h.busy_detail}` : " · GPU 推理中";
      const pctText = h.busy_progress_pct != null ? ` (${Math.round(Number(h.busy_progress_pct))}%)` : "";
      $("topStatusLabel").innerHTML = `<span class="status-resident-tag">${esc(actName)}${esc(detail)}${esc(pctText)}</span>`;
    } else if (hasDiskSync) {
      const [mid, st] = runningDiskEntries[0];
      const name = MODELS[mid] ? MODELS[mid].railName : mid;
      const pct = Math.round(Number(st.progress_pct || 0));
      const spd = Number(st.speed_mb_s || 0) > 0 ? ` · ${Number(st.speed_mb_s).toFixed(0)} MB/s` : "";
      const more = runningDiskEntries.length > 1 ? ` 等${runningDiskEntries.length}项` : "";
      $("topStatusLabel").innerHTML = `<span class="status-resident-tag">拉取磁盘 ${esc(name)} ${pct}%${esc(spd)}${esc(more)}</span>`;
    } else {
      const ramChunk = rTotal > 0
        ? ` <span class="status-sep">·</span> 内存 <span class="tabular">${rUsed.toFixed(1)}/${rTotal.toFixed(0)}G</span>`
        : "";

      if (h.cuda_available && vTotal > 0) {
        const gpuShort = (h.gpu_name || "GPU").replace(/^NVIDIA\s+/i, "");
        $("topStatusLabel").innerHTML = `${esc(gpuShort)} <span class="status-sep">·</span> 显存 <span class="tabular">${vUsed.toFixed(1)}/${vTotal.toFixed(0)}G</span>${ramChunk}${resLabel ? ` <span class="status-sep">·</span> <span class="status-resident-tag">${esc(resLabel)}</span>` : ""}`;
      } else {
        $("topStatusLabel").innerHTML = `本地模式${ramChunk}${resLabel ? ` <span class="status-sep">·</span> <span class="status-resident-tag">${esc(resLabel)}</span>` : ""}`;
      }
    }

    const activeCount = (h.queue_length || 0) + (h.running_tasks || 0);
    const badge = $("navTaskBadge");
    badge.textContent = String(activeCount);
    badge.classList.toggle("show", activeCount > 0);
  }

  /* 单模型卡片内嵌实时进度条（磁盘拉取 / 内存装卸 / 显存迁移 / 推理进度） */
  function renderModelProgressBarHtml(id, meta) {
    const sync = (appState.diskOps && appState.diskOps[id]) || (meta && meta.disk_sync) || null;
    if (sync && sync.status === "running") {
      const pct = Math.min(100, Math.max(0, Number(sync.progress_pct || 0)));
      const spd = Number(sync.speed_mb_s || 0);
      const eta = fmtEta(sync.eta_sec);
      const leftText = [
        `拉取到磁盘 ${pct.toFixed(1)}%`,
        sync.phase && sync.phase!=="传输" ? sync.phase : "",
        spd > 0 ? `本次 ${spd.toFixed(1)} MB/s` : "",
        eta ? `剩余 ${eta}` : "",
      ].filter(Boolean).join(" · ");
      const copied = Number(sync.copied_gb || 0).toFixed(2);
      const total = Number(sync.total_gb || 0).toFixed(2);
      const filesPart = sync.total_files > 0 ? ` · ${sync.done_files}/${sync.total_files}` : "";
      const rightText = Number(sync.total_gb || 0) > 0
        ? `累计 ${copied}/${total} GiB${filesPart}`
        : (sync.scanned_files ? "已扫描 " + sync.scanned_files + " 个文件" : (sync.message || "扫描中")) + " · " + Math.floor(sync.elapsed_sec || 0) + " 秒";
      return `
        <div class="stage-progress-box">
          <div class="stage-progress-head">
            <span class="stage-progress-label" title="${esc(sync.current_file || leftText)}">${esc(leftText)}</span>
            <span class="stage-progress-meta">${esc(rightText)}</span>
          </div>
          <div class="stage-progress-track">
            <div class="stage-progress-fill disk" style="width:${pct}%"></div>
          </div>
        </div>
      `;
    }

    if (sync && sync.status === "failed") {
      const reason = sync.error || sync.message || "未知错误，请检查后端日志";
      return `
        <div class="stage-progress-box error" title="${esc(reason)}">
          <div class="stage-progress-head">
            <span class="stage-progress-label">拉取磁盘失败：${esc(reason)}</span>
            <span class="stage-progress-meta">可重试</span>
          </div>
        </div>
      `;
    }

    const op = appState.resourceOp;
    const opRunning = Boolean(op && op.status === "running");
    if (opRunning && op.model === id) {
      const pct = op.progress_pct != null ? Math.min(100, Math.max(0, Number(op.progress_pct))) : null;
      const sec = Math.floor(Number(op.elapsed_sec || 0));
      const rightText = pct != null ? `${Math.round(pct)}% · ${sec}s` : `${sec}s`;
      return `
        <div class="stage-progress-box">
          <div class="stage-progress-head">
            <span class="stage-progress-label">${esc(op.message || "资源调度中...")}</span>
            <span class="stage-progress-meta">${esc(rightText)}</span>
          </div>
          <div class="stage-progress-track">
            <div class="stage-progress-fill${pct == null ? " indeterminate" : ""}" style="width:${pct != null ? pct : 45}%"></div>
          </div>
        </div>
      `;
    }

    const h = appState.health || {};
    if (!opRunning && h.busy && h.active_model === id) {
      const pct = h.busy_progress_pct != null ? Math.min(100, Math.max(0, Number(h.busy_progress_pct))) : null;
      const rightText = pct != null ? `${Math.round(pct)}%` : "推理中";
      return `
        <div class="stage-progress-box">
          <div class="stage-progress-head">
            <span class="stage-progress-label">${esc(h.busy_detail || "GPU 推理执行中...")}</span>
            <span class="stage-progress-meta">${esc(rightText)}</span>
          </div>
          <div class="stage-progress-track">
            <div class="stage-progress-fill${pct == null ? " indeterminate" : ""}" style="width:${pct != null ? pct : 45}%"></div>
          </div>
        </div>
      `;
    }

    return "";
  }

  /* 通用：生成单模型的「本地磁盘 → 系统内存 → GPU 显存」四级门槛手动控制按钮组 */
  function residencyWarning(meta) {
    const evidence = meta.evidence;
    if (!evidence || evidence.evidence_status === "verified") return "";
    const elapsed = Math.max(0, Math.floor(Date.now() / 1000 - evidence.last_verified_at));
    const age = evidence.last_verified_at ? "上次确认 " + elapsed + " 秒前" : "尚无有效位置记录";
    const info = [age, evidence.last_verified_state?.device_detail, evidence.reason, JSON.stringify(evidence.components || {})].filter(Boolean).join(" · ");
    const label = evidence.evidence_status === "mixed" ? "部分权重已迁移" : "位置待确认";
    return '<span class="badge warn" title="' + esc(info) + '">' + label + '</span>';
  }

  function buildModelResourceControlsHtml(id, meta) {
    const inVram = Boolean(meta && (meta.in_vram || meta.resident));
    const inRam = Boolean(meta && meta.in_ram) && !inVram;
    const driveReady = meta && meta.drive_ready !== undefined
      ? Boolean(meta.drive_ready)
      : Boolean(meta && meta.disk_ready);
    const needsDiskSync = Boolean(meta && meta.needs_disk_sync);
    const localDiskReady = meta?.local_disk_ready === true;
    const uncertain = meta?.evidence && meta.evidence.evidence_status !== "verified";
    const cachedGb = Number((meta && meta.local_cached_gb) || 0);
    const sync = (appState.diskOps && appState.diskOps[id]) || (meta && meta.disk_sync) || null;
    const isSyncing = Boolean(sync && sync.status === "running");
    const syncFailed = sync?.status === "failed";

    const op = appState.resourceOp;
    const opRunning = Boolean(op && op.status === "running");
    const opSec = opRunning ? Math.floor(Number(op.elapsed_sec || 0)) : 0;
    const opPct = opRunning && op.progress_pct != null ? ` ${Math.round(Number(op.progress_pct))}%` : "";
    const h = appState.health || {};
    const gpuBusy = Boolean(h.busy);
    const activeModel = h.active_model || null;
    const opLocked = opRunning;
    const busyTip = opRunning
      ? `后台正在执行：${op.message || "资源调度"}`
      : (gpuBusy && activeModel
        ? `当前正在执行 ${MODELS[activeModel] ? MODELS[activeModel].shortName : activeModel}${h.busy_detail ? `（${h.busy_detail}）` : ""}，资源操作将按提交顺序排队`
        : "");

    const isThisVramLoad = opRunning && op.action === "preload_vram" && op.model === id;
    const isThisVramUnload = opRunning && op.action === "unload_vram" && (op.model === id || op.model === null);
    const isThisRamLoad = opRunning && op.action === "preload_ram" && op.model === id;
    const isThisRamUnload = opRunning && op.action === "unload_ram" && (op.model === id || op.model === null);

    // 1. 本地高速磁盘缓存按钮（仅云盘挂载模式展示）
    let diskBtn = "";
    if (needsDiskSync) {
      if (isSyncing) {
        const pct = Math.round(Number(sync.progress_pct || 0));
        diskBtn = `<button type="button" class="res-btn disk-syncing" data-cancel-disk-sync="${id}" title="点击取消拉取（已落盘文件保留，下次可续传）">取消拉取 ${pct}%</button>`;
      } else if (!localDiskReady || syncFailed || meta?.update_available) {
        if (driveReady || syncFailed || meta?.drive_checked === false) {
          const label = meta?.update_available ? "更新本地快照" : syncFailed ? "重试拉取" : (cachedGb > 0 ? "继续拉取" : "拉取到磁盘");
          const blocked = inRam || inVram || uncertain || (opRunning && (!op.model || op.model === id));
          const tip = blocked ? "请先完成资源操作并卸载该模型" : "从 Google Drive 拉取至本地 SSD，复用已完成的文件";
          diskBtn = `<button type="button" class="res-btn" data-sync-disk="${id}" ${blocked ? "disabled" : ""} title="${esc(tip)}">${label}</button>`;
        } else {
          diskBtn = `<button type="button" class="res-btn unready" data-sync-disk="${id}" title="重新检查云盘权重并拉取至本地 SSD">重新检查云盘</button>`;
        }
      }
      if (!isSyncing && (localDiskReady || syncFailed || cachedGb > 0)) {
        const cantClear = inRam || inVram || uncertain || (opRunning && (!op.model || op.model === id));
        const tip = inRam || inVram
          ? "请先点击「卸载内存」后再清理本地磁盘缓存"
          : (busyTip || "清理该模型的本地 SSD 缓存，保留云盘原文件");
        const label = localDiskReady && !syncFailed ? "已落盘" : "清理缓存";
        diskBtn += `<button type="button" class="res-btn${localDiskReady ? " disk-ready" : ""}" data-clear-disk="${id}" ${cantClear ? "disabled" : ""} title="${esc(tip)}">${label}</button>`;
      }
    }

    // 2. 系统内存（RAM）按钮：严格依赖 localDiskReady
    let ramBtn = "";
    if (isThisRamLoad) {
      ramBtn = `<button type="button" class="res-btn busy-op" disabled title="${esc(op.message || "")}">入驻内存${esc(opPct)} ${opSec}s</button>`;
    } else if (isThisRamUnload) {
      ramBtn = `<button type="button" class="res-btn busy-op" disabled title="${esc(op.message || "")}">卸载内存${esc(opPct)} ${opSec}s</button>`;
    } else if (inRam || inVram || uncertain) {
      const tip = inVram
        ? "彻底清空该模型占用的显存与内存并归还操作系统（如只想腾显存请点「退回内存」）"
        : "从系统内存彻底卸载并归还操作系统";
      ramBtn = `<button type="button" class="res-btn active-ram" data-unload-ram="${id}" ${opLocked ? "disabled" : ""} title="${esc(busyTip || tip)}">卸载内存</button>`;
    } else if (!localDiskReady || isSyncing) {
      const tip = isSyncing
        ? "正在拉取到本地高速磁盘，完成后自动解锁"
        : (!driveReady
          ? "云盘权重未就绪，请先确认挂载 Google Drive"
          : "请先点击「拉取到磁盘」将模型落盘到本地 SSD 后再入驻内存");
      ramBtn = `<button type="button" class="res-btn" disabled title="${esc(tip)}">入驻内存</button>`;
    } else {
      ramBtn = `<button type="button" class="res-btn" data-preload-ram="${id}" ${opLocked ? "disabled" : ""} title="${esc(busyTip || "从本地高速磁盘读入系统内存 RAM 常驻（0 显存占用，多模型可共存）")}">入驻内存</button>`;
    }

    // 3. GPU 显存（VRAM）按钮：严格要求先入驻内存，绝不允许绕过内存直接加载显存
    let vramBtn = "";
    if (isThisVramLoad) {
      vramBtn = `<button type="button" class="res-btn busy-op" disabled title="${esc(op.message || "")}">加载显存${esc(opPct)} ${opSec}s</button>`;
    } else if (isThisVramUnload) {
      vramBtn = `<button type="button" class="res-btn busy-op" disabled title="${esc(op.message || "")}">退回内存${esc(opPct)} ${opSec}s</button>`;
    } else if (inVram || (uncertain && meta.evidence.components && (meta.evidence.last_verified_state?.in_vram || meta.evidence.offload_hooks))) {
      vramBtn = `<button type="button" class="res-btn active-vram" data-unload-vram="${id}" ${opLocked ? "disabled" : ""} title="${esc(busyTip || "从 GPU 显存安全退回至系统内存保留，立刻腾出显存")}">退回内存</button>`;
    } else if (inRam && localDiskReady && !isSyncing) {
      vramBtn = `<button type="button" class="res-btn" data-preload-vram="${id}" ${opLocked ? "disabled" : ""} title="${esc(busyTip || "从系统内存极速迁入 GPU 显存（支持多模型共存，不自动卸载旧显存）")}">加载显存</button>`;
    } else {
      const tip = isSyncing
        ? "正在拉取到本地磁盘，需先落盘再入驻内存，最后加载显存"
        : (!localDiskReady
          ? "请先拉取到磁盘，再入驻内存，最后加载显存"
          : "默认不能直接加载到显存，请先点击「入驻内存」");
      vramBtn = `<button type="button" class="res-btn" disabled title="${esc(tip)}">加载显存</button>`;
    }

    return `${diskBtn}${ramBtn}${vramBtn}`;
  }

  function bindResourceControlEvents(container) {
    container.querySelectorAll("[data-sync-disk]").forEach((btn) => {
      btn.addEventListener("click", () => syncModelToDisk(btn.dataset.syncDisk));
    });
    container.querySelectorAll("[data-cancel-disk-sync]").forEach((btn) => {
      btn.addEventListener("click", () => cancelModelDiskSync(btn.dataset.cancelDiskSync));
    });
    container.querySelectorAll("[data-clear-disk]").forEach((btn) => {
      btn.addEventListener("click", () => clearModelDiskCache(btn.dataset.clearDisk));
    });
    container.querySelectorAll("[data-preload-vram]").forEach((btn) => {
      btn.addEventListener("click", () => preloadModel(btn.dataset.preloadVram));
    });
    container.querySelectorAll("[data-unload-vram]").forEach((btn) => {
      btn.addEventListener("click", () => unloadVram(btn.dataset.unloadVram));
    });
    container.querySelectorAll("[data-preload-ram]").forEach((btn) => {
      btn.addEventListener("click", () => preloadRamModel(btn.dataset.preloadRam));
    });
    container.querySelectorAll("[data-unload-ram]").forEach((btn) => {
      btn.addEventListener("click", () => unloadRam(btn.dataset.unloadRam));
    });
  }

  function formatVramBadgeLabel(devDetail, evidence) {
    const d = String(devDetail || "");
    if (d === "cuda:auto_offload" || d === "comfyui:managed_vram") {
      const usage = Object.entries(evidence?.device_bytes || {}).map(([device, size]) =>
        device + " " + (size / 1024 ** 3).toFixed(2) + " GiB"
      ).join(" · ");
      return {
        label: "受管显存（按需迁移）",
        tip: `调度模式 ${d}（引擎已激活，组件可以在 CPU 与 GPU 之间迁移）${usage ? " · " + usage : ""}`,
      };
    }
    return {
      label: "显存驻留",
      tip: `真实物理位置: ${d || "vram"}`,
    };
  }

  function renderOverview(h, latency) {
    const hasCuda = Boolean(h.cuda_available && Number(h.vram_total_gb || 0) > 0);
    const vTotal = Number(h.vram_total_gb || 0);
    const vUsed = Number(h.vram_used_gb || 0);
    const vPct = Math.min(100, Math.max(0, Number(h.vram_utilization_pct || 0)));
    const gpuUtil = Math.min(100, Math.max(0, Number(h.gpu_utilization_pct || 0)));
    $("ovVram").textContent = hasCuda ? `${vUsed.toFixed(2)} / ${vTotal.toFixed(2)} GB` : "无独立显存";
    $("ovVramBar").style.width = `${vPct}%`;
    $("ovVramSub").textContent = hasCuda
      ? `${h.gpu_name} · 显存 ${vPct.toFixed(1)}% · 算力 ${gpuUtil.toFixed(0)}%`
      : `本地 CPU 环境 · 响应 ${latency} ms`;

    const rTotal = Number(h.ram_total_gb || 0);
    const rUsed = Number(h.ram_used_gb || 0);
    const rPct = Math.min(100, Math.max(0, Number(h.ram_utilization_pct || 0)));
    const ramNames = (h.ram_models || [])
      .map((mid) => occupantName(h, mid))
      .join("、");
    $("ovRam").textContent = rTotal > 0 ? `${rUsed.toFixed(2)} / ${rTotal.toFixed(2)} GB` : "--";
    $("ovRamBar").style.width = `${rPct}%`;
    $("ovRamSub").textContent = ramNames
      ? `已用 ${rPct.toFixed(1)}% · 常驻：${ramNames}`
      : `已用 ${rPct.toFixed(1)}% · 无模型常驻内存`;

    const op = h.resource_op;
    const opRunning = Boolean(op && op.status === "running");
    const vramList = Array.isArray(h.vram_models) && h.vram_models.length
      ? h.vram_models
      : (h.resident_model ? [h.resident_model] : []);
    const vramNames = vramList.map((mid) => occupantName(h, mid)).join("、");
    if (vramList.length === 0) {
      $("ovResident").textContent = "显存空闲";
    } else if (vramList.length === 1) {
      $("ovResident").textContent = occupantName(h, vramList[0], "shortName");
    } else {
      $("ovResident").textContent = `${vramList.length} 个模型共存`;
    }

    const diskFree = Number(h.disk_free_gb || 0);
    const diskTotal = Number(h.disk_total_gb || 0);
    const subSvc = h.subservices || {};
    const activeSub = [];
    if (subSvc.comfyui && subSvc.comfyui !== "stopped") {
      activeSub.push(subSvc.comfyui === "busy" ? "ComfyUI 繁忙" : "ComfyUI 在线");
    }
    if (subSvc.asr_daemon === "running") activeSub.push("ASR 守护在线");
    const envMeta = [
      vramList.length > 1 ? `显存：${vramNames}` : "",
      `响应 ${latency}ms`,
      diskTotal > 0 ? `本地盘余 ${diskFree.toFixed(0)}G` : "",
      activeSub.length ? activeSub.join(" / ") : "",
    ].filter(Boolean).join(" · ");

    const actName = h.active_model && MODELS[h.active_model] ? MODELS[h.active_model].shortName : (h.active_model || "");
    $("ovBusy").textContent = opRunning
      ? `后台执行：${op.message || ""}${op.progress_pct != null ? ` ${Math.round(Number(op.progress_pct))}%` : ""} (${Math.floor(Number(op.elapsed_sec || 0))}s)`
      : h.busy
      ? `执行中：${actName}${h.busy_detail ? ` · ${h.busy_detail}` : ""}${h.busy_progress_pct != null ? ` (${Math.round(Number(h.busy_progress_pct))}%)` : ""}`
      : envMeta;
    $("ovQueue").textContent = String((h.queue_length || 0) + (h.running_tasks || 0));
    $("ovRunning").textContent = `排队 ${h.queue_length || 0} · 运行 ${h.running_tasks || 0}`;

    $("btnUnloadOverview").disabled = opRunning;
    $("btnUnloadRamOverview").disabled = opRunning;

    const grid = $("overviewModelsGrid");
    grid.innerHTML = MODEL_ORDER.map((id) => {
      const spec = MODELS[id];
      const meta = appState.modelsMeta[id] || {};
      const inVram = Boolean(meta.in_vram || meta.resident);
      const inRam = Boolean(meta.in_ram) && !inVram;
      const driveReady = meta.drive_ready !== undefined ? Boolean(meta.drive_ready) : Boolean(meta.disk_ready);
      const needsDiskSync = Boolean(meta.needs_disk_sync);
      const localDiskReady = meta.local_disk_ready === true;
      const sync = (appState.diskOps && appState.diskOps[id]) || meta.disk_sync || null;
      const isSyncing = Boolean(sync && sync.status === "running");
      const devDetail = meta.device_detail || "";
      const badges = [];
      badges.push(residencyWarning(meta));
      if (inVram) {
        const vb = formatVramBadgeLabel(devDetail, meta.evidence);
        badges.push(`<span class="badge ok" title="${esc(vb.tip)}">${esc(vb.label)}</span>`);
      } else if (inRam) {
        badges.push(`<span class="badge accent" title="真实物理位置: ${esc(devDetail || "cpu:ram")}">内存常驻</span>`);
      } else if (isSyncing) {
        badges.push(`<span class="badge warn">拉取磁盘 ${Math.round(Number(sync.progress_pct || 0))}%</span>`);
      } else {
        badges.push(localDiskReady ? `<span class="badge accent">${esc(spec.tag)}</span>` : `<span class="badge">${esc(spec.tag)}</span>`);
      }

      const vramHint = meta.vram_hint_gb ? `显存 ~${meta.vram_hint_gb}G` : "";
      const ramHint = meta.ram_hint_gb ? `内存 ~${meta.ram_hint_gb}G` : "";
      const hintLine = [vramHint, ramHint].filter(Boolean).join(" · ");
      const sizeSuffix = Number(meta.total_size_gb || 0) > 0 ? ` (${Number(meta.total_size_gb).toFixed(1)}G)` : "";

      let statusHtml = "";
      if (!driveReady && !localDiskReady && !isSyncing) {
        statusHtml = `<span class="model-meta-status unready">${meta.drive_checked === false ? "云盘待检查" : "云盘待挂载"}</span>`;
      } else if (isSyncing) {
        statusHtml = `<span class="model-meta-status syncing">拉取磁盘 ${Math.round(Number(sync.progress_pct || 0))}%</span>`;
      } else if (needsDiskSync && !localDiskReady) {
        const cachedPart = Number(meta.local_cached_gb || 0) > 0
          ? `已缓存 ${Number(meta.local_cached_gb).toFixed(1)}/${Number(meta.total_size_gb || 0).toFixed(1)}G`
          : `云盘就绪${sizeSuffix} · 未拉磁盘`;
        statusHtml = `<span class="model-meta-status pending-disk" title="权重位于慢速云盘，请先拉取到本地高速 SSD">${esc(cachedPart)}</span>`;
      } else if ((inVram || inRam) && devDetail && devDetail !== "unloaded") {
        statusHtml = `<span class="model-meta-status ready" title="真实物理位置: ${esc(devDetail)}"><span>磁盘就绪</span><span class="model-meta-dev">· ${esc(devDetail)}</span></span>`;
      } else {
        statusHtml = `<span class="model-meta-status ready">磁盘就绪${esc(sizeSuffix)}</span>`;
      }

      const progressBarHtml = renderModelProgressBarHtml(id, meta);

      return `
        <div class="model-card">
          <div>
            <div class="model-card-head">
              <div class="model-card-brand">
                <span class="logo-avatar">
                  <img class="vendor-logo lg" src="${esc(spec.logo)}" alt="${esc(spec.shortName)}" />
                </span>
                <div style="min-width:0">
                  <div class="model-card-name">${esc(spec.shortName)}</div>
                  <div class="model-card-vendor">${esc(spec.vendor)}</div>
                </div>
              </div>
              <div class="row-inline">${badges.join("")}</div>
            </div>
            <p class="model-card-desc" style="margin-top:14px">${esc(spec.summary)}</p>
          </div>
          <div class="model-card-foot">
            <div class="model-card-meta-row">
              <span class="model-meta-spec">${esc(hintLine)}</span>
              ${statusHtml}
            </div>
            ${progressBarHtml}
            <div class="model-card-actions">
              <div class="res-ctrl-group">${buildModelResourceControlsHtml(id, meta)}</div>
              <button type="button" class="btn sm tonal" data-open-model="${id}">打开</button>
            </div>
          </div>
        </div>
      `;
    }).join("");

    grid.querySelectorAll("[data-open-model]").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.dataset.openModel, true));
    });
    bindResourceControlEvents(grid);
  }

  async function syncModelToDisk(modelId) {
    const name = MODELS[modelId] ? MODELS[modelId].shortName : modelId;
    try {
      const resp = await fetch(`${appState.origin}/api/v1/system/disk/sync`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ model: modelId }),
      });
      if (!resp.ok) throw new Error(await parseErrorResponse(resp));
      const data = await resp.json();
      if (data.sync) {
        appState.diskOps[modelId] = data.sync;
        appState.lastNotifiedDiskSync[modelId] = "running";
      }
      ensureResourceOpPolling();
      toast(`已开始将 ${name} 多并发拉取到本地高速 SSD 磁盘`);
      await refreshAllStatus(false, false);
    } catch (err) {
      toast(err.message, "err");
      await refreshAllStatus(false, false);
    }
  }

  async function cancelModelDiskSync(modelId) {
    const name = MODELS[modelId] ? MODELS[modelId].shortName : modelId;
    try {
      const resp = await fetch(`${appState.origin}/api/v1/system/disk/cancel`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ model: modelId, op_id: appState.diskOps[modelId]?.op_id }),
      });
      if (!resp.ok) throw new Error(await parseErrorResponse(resp));
      const data = await resp.json();
      if (data.sync) appState.diskOps[modelId] = data.sync;
      toast(data.cancelled ? `正在取消 ${name} 的本地磁盘拉取...` : `${name} 当前没有正在拉取的任务`);
      await refreshAllStatus(false, false);
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function clearModelDiskCache(modelId) {
    const name = MODELS[modelId] ? MODELS[modelId].shortName : modelId;
    const meta = appState.modelsMeta[modelId];
    if (meta && (meta.in_ram || meta.in_vram || meta.resident)) {
      toast(`${name} 当前仍在内存或显存中，请先点击「卸载内存」后再清理本地磁盘缓存`, "err");
      return;
    }
    try {
      const resp = await fetch(`${appState.origin}/api/v1/system/disk/clear`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ model: modelId, op_id: appState.diskOps[modelId]?.op_id }),
      });
      if (!resp.ok) throw new Error(await parseErrorResponse(resp));
      const data = await resp.json();
      const freed = Number(data.freed_gb || 0);
      toast(`已清理 ${name} 本地 SSD 缓存${freed > 0 ? `（释放 ${freed.toFixed(2)} GB）` : ""}，云盘原文件未动`, "ok");
      await refreshAllStatus(false, true);
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function triggerAsyncResourceOp(endpoint, body, startTip) {
    try {
      const resp = await fetch(`${appState.origin}${endpoint}`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ ...body, async_mode: true }),
      });
      if (!resp.ok) throw new Error(await parseErrorResponse(resp));
      const data = await resp.json();
      if (data.resource_op) {
        appState.resourceOp = data.resource_op;
        if (appState.health) appState.health.resource_op = data.resource_op;
        ensureResourceOpPolling();
      }
      toast(startTip);
      await refreshAllStatus(false, false);
    } catch (err) {
      toast(err.message, "err");
      await refreshAllStatus(false, false);
    }
  }

  async function unloadVram(modelId = null) {
    const tip = modelId && MODELS[modelId]
      ? `正在将 ${MODELS[modelId].shortName} 从显存退回系统内存保留...`
      : "正在将全部显存模型退回系统内存保留...";
    await triggerAsyncResourceOp(
      "/api/v1/system/vram/unload",
      modelId ? { model: modelId, keep_in_ram: true } : { keep_in_ram: true },
      tip,
    );
  }

  async function preloadModel(modelId) {
    const meta = appState.modelsMeta[modelId];
    const name = MODELS[modelId] ? MODELS[modelId].shortName : modelId;
    if (!meta?.local_disk_ready || !meta.in_ram) {
      const localOk = meta && (meta.local_disk_ready === true);
      toast(
        localOk
          ? `${name} 尚未入驻内存，默认不能直接加载到显存，请先点击「入驻内存」`
          : `${name} 尚未拉取到本地磁盘，请先「拉取到磁盘」再「入驻内存」`,
        "err",
      );
      return;
    }
    await triggerAsyncResourceOp(
      "/api/v1/system/vram/preload",
      { model: modelId },
      `正在将 ${name} 从系统内存迁入 GPU 显存（支持多模型共存，请看进度条）`,
    );
  }

  async function preloadRamModel(modelId) {
    const meta = appState.modelsMeta[modelId];
    const name = MODELS[modelId] ? MODELS[modelId].shortName : modelId;
    const localOk = meta && (meta.local_disk_ready === true);
    if (!localOk) {
      toast(`${name} 尚未拉取到本地高速磁盘，请先点击「拉取到磁盘」`, "err");
      return;
    }
    await triggerAsyncResourceOp(
      "/api/v1/system/ram/preload",
      { model: modelId },
      `正在将 ${name} 从本地高速磁盘读入系统内存（0 显存占用）`,
    );
  }

  async function unloadRam(modelId = null) {
    const tip = modelId && MODELS[modelId]
      ? `正在彻底卸载 ${MODELS[modelId].shortName} 系统内存并归还操作系统...`
      : "正在清空全部系统内存与显存并归还操作系统...";
    await triggerAsyncResourceOp("/api/v1/system/ram/unload", modelId ? { model: modelId } : {}, tip);
  }

  /* ================= 附件芯片与现代上传组件（完整覆盖 File / URL / Base64） ================= */
  function pushMediaChip(chips, mediaObj, label, clearAttr) {
    if (mediaObj.mode === "file" && mediaObj.file) {
      chips.push({
        label,
        name: mediaObj.file.name,
        size: fmtSize(mediaObj.file.size),
        thumb: mediaObj.previewUrl,
        clearAttr,
      });
    } else if (mediaObj.mode === "url" && mediaObj.url.trim()) {
      const u = mediaObj.url.trim();
      chips.push({
        label,
        name: u,
        size: "URL",
        thumb: u,
        clearAttr,
      });
    } else if (mediaObj.mode === "base64" && mediaObj.base64.trim()) {
      const b = mediaObj.base64.trim();
      chips.push({
        label,
        name: "Base64 图像数据",
        size: `${Math.round(b.length / 1024)} KB`,
        thumb: b.startsWith("data:image/") ? b : "",
        clearAttr,
      });
    }
  }

  function renderComposerAttachChips(modelId) {
    const f = appState.forms[modelId];
    const chips = [];

    if (modelId === "minimax_h3") {
      pushMediaChip(chips, f.first_frame, "首帧", `data-clear-media="first_frame"`);
      pushMediaChip(chips, f.last_frame, "尾帧", `data-clear-media="last_frame"`);
    } else if (modelId === "flux3_klein") {
      f.refs.forEach((ref, idx) => {
        pushMediaChip(chips, ref, `<ref_image_${idx}>`, `data-ref-del="${idx}"`);
      });
    }

    if (!chips.length) return "";
    return `
      <div class="attach-chips-row">
        ${chips.map((c) => `
          <div class="attach-chip">
            ${c.thumb ? `<img class="attach-thumb" src="${esc(c.thumb)}" alt="" onerror="this.style.display='none'" />` : `<span class="attach-file-icon">${fileAddIconSvg(18)}</span>`}
            <div class="attach-meta">
              <span class="attach-name">${esc(c.name)}</span>
              <span class="attach-sub">${esc(c.label)} · ${esc(c.size)}</span>
            </div>
            <button type="button" class="attach-remove" ${c.clearAttr} title="移除">×</button>
          </div>
        `).join("")}
      </div>
    `;
  }

  function renderStageAudioUploader(mediaObj, prefix) {
    const modes = [["file", "本地上传"], ["url", "公网 URL"], ["base64", "Base64"]];
    const seg = modes
      .map(([m, t]) => `<button type="button" class="seg-btn ${mediaObj.mode === m ? "active" : ""}" data-media-mode="${prefix}:${m}">${t}</button>`)
      .join("");

    let body = "";
    if (mediaObj.mode === "file") {
      if (mediaObj.file) {
        const audioPreview = mediaObj.previewUrl && mediaObj.file.type && mediaObj.file.type.startsWith("audio/")
          ? `<audio controls src="${esc(mediaObj.previewUrl)}" style="width:100%;height:36px;margin-top:8px"></audio>`
          : "";
        body = `
          <div>
            <div class="attach-chips-row" style="margin-bottom:0">
              <div class="attach-chip" style="max-width:100%;flex:1">
                <span class="attach-file-icon">${audioIconSvg()}</span>
                <div class="attach-meta" style="flex:1">
                  <span class="attach-name">${esc(mediaObj.file.name)}</span>
                  <span class="attach-sub">${esc(fmtSize(mediaObj.file.size))} · 已就绪</span>
                </div>
                <label class="btn sm ghost" style="cursor:pointer">
                  更换
                  <input class="sr-file-input" type="file" accept="audio/*,video/*" data-media-file="${prefix}" />
                </label>
                <button type="button" class="attach-remove" data-clear-media="${prefix}" title="移除">×</button>
              </div>
            </div>
            ${audioPreview}
          </div>
        `;
      } else {
        body = `
          <label class="upload-dropcard" data-drop-target="${prefix}">
            <input class="sr-file-input" type="file" accept="audio/*,video/*" data-media-file="${prefix}" />
            <span class="upload-icon-circle">${fileAddIconSvg(20)}</span>
            <div class="upload-copy">
              <div class="upload-title">点击选择音频 / 视频文件，或直接拖拽到此处</div>
              <div class="upload-sub">支持 WAV · MP3 · FLAC · M4A · MP4 · MOV（视频自动提取 16kHz 音轨）</div>
            </div>
          </label>
        `;
      }
    } else if (mediaObj.mode === "url") {
      body = `<input class="input mono" type="url" placeholder="粘贴公网音频或视频直链，例如 https://example.com/audio.wav" value="${esc(mediaObj.url)}" data-media-url="${prefix}" />`;
    } else {
      body = `<textarea class="textarea mono" rows="2" placeholder="粘贴 Base64 或 data:audio/wav;base64,... 字符串" data-media-b64="${prefix}">${esc(mediaObj.base64)}</textarea>`;
    }

    return `
      <div class="media-stage-head">
        <span class="field-label">音视频输入</span>
        <div class="segmented">${seg}</div>
      </div>
      ${body}
    `;
  }

  function renderCompactImageUploader(label, hint, prefix, mediaObj) {
    const modes = [["file", "本地"], ["url", "URL"], ["base64", "B64"]];
    const seg = modes
      .map(([m, t]) => `<button type="button" class="seg-btn ${mediaObj.mode === m ? "active" : ""}" data-media-mode="${prefix}:${m}">${t}</button>`)
      .join("");

    let body = "";
    if (mediaObj.mode === "file") {
      if (mediaObj.file) {
        body = `
          <div class="attach-chip" style="max-width:100%">
            ${mediaObj.previewUrl ? `<img class="attach-thumb" src="${esc(mediaObj.previewUrl)}" alt="" />` : `<span class="attach-file-icon">${fileAddIconSvg(16)}</span>`}
            <div class="attach-meta" style="flex:1">
              <span class="attach-name">${esc(mediaObj.file.name)}</span>
              <span class="attach-sub">${esc(fmtSize(mediaObj.file.size))}</span>
            </div>
            <button type="button" class="attach-remove" data-clear-media="${prefix}" title="移除">×</button>
          </div>
        `;
      } else {
        body = `
          <label class="upload-dropcard compact" data-drop-target="${prefix}">
            <input class="sr-file-input" type="file" accept="image/*" data-media-file="${prefix}" />
            <span class="upload-icon-circle">${fileAddIconSvg(16)}</span>
            <div class="upload-copy">
              <div class="upload-title" style="font-size:12.5px">点击或拖入图片</div>
              <div class="upload-sub" style="font-size:11px">PNG / JPG / WEBP</div>
            </div>
          </label>
        `;
      }
    } else if (mediaObj.mode === "url") {
      body = `<input class="input mono" type="url" placeholder="https://..." value="${esc(mediaObj.url)}" data-media-url="${prefix}" />`;
    } else {
      body = `<textarea class="textarea mono" rows="2" placeholder="data:image/png;base64,..." data-media-b64="${prefix}">${esc(mediaObj.base64)}</textarea>`;
    }

    return `
      <div class="sub-card">
        <div class="field-head">
          <span class="field-label">${esc(label)}</span>
          <div class="segmented">${seg}</div>
        </div>
        ${body}
        ${hint ? `<div class="field-hint">${esc(hint)}</div>` : ""}
      </div>
    `;
  }

  /* ================= 视觉创作类底部悬浮创作栏（仅 minimax_h3 / flux3_klein 使用） ================= */
  function buildCreativeComposerHtml(modelId) {
    const f = appState.forms[modelId];
    const spec = MODELS[modelId];

    if (modelId === "minimax_h3") {
      return `
        ${renderComposerAttachChips(modelId)}
        <textarea class="composer-textarea" rows="3" maxlength="4000" placeholder="描述你想生成的视频画面、镜头运动与声音..." data-bind="prompt">${esc(f.prompt)}</textarea>
        <div class="composer-bar">
          <div class="composer-tools">
            <label class="tool-pill" title="上传 1 张图片作为图生视频首帧">
              <input class="sr-file-input" type="file" accept="image/*" data-quick-media="first_frame" />
              <span>+ 上传首帧（图生视频）</span>
            </label>
            <label class="tool-pill" title="可选上传尾帧，与首帧组成起止过渡视频">
              <input class="sr-file-input" type="file" accept="image/*" data-quick-media="last_frame" />
              <span>+ 添加尾帧（选填）</span>
            </label>
          </div>
          <button type="button" class="btn primary" id="btnRunModel">${esc(spec.actionLabel)}</button>
        </div>
      `;
    }

    return `
      ${renderComposerAttachChips(modelId)}
      <textarea class="composer-textarea" rows="3" maxlength="8000" placeholder="描述你想生成的图像，或结合 <ref_image_0> 输入多图编辑指令..." data-bind="prompt">${esc(f.prompt)}</textarea>
      <div class="composer-bar">
        <div class="composer-tools">
          <label class="tool-pill" title="上传最多 10 张本地参考图，顺序映射 <ref_image_0>..<ref_image_9>">
            <input class="sr-file-input" type="file" accept="image/*" multiple data-quick-flux-refs="1" />
            <span>+ 上传参考图 (${f.refs.length}/10)</span>
          </label>
        </div>
        <button type="button" class="btn primary" id="btnRunModel">${esc(spec.actionLabel)}</button>
      </div>
    `;
  }

  /* ================= 右侧规范运行参数栏：严格分为「主要参数」与「次要参数（均有默认值）」 ================= */
  function buildSettingsHtml(modelId) {
    const f = appState.forms[modelId];

    if (modelId === "minimax_h3") {
      const [rw, rh] = resolveMiniMaxSize(f.aspect_ratio, f.resolution, f.customSize, f.width, f.height);
      const fpsVal = Number(f.fps || 24);
      const effFrames = f.lengthMode === "frames"
        ? align17k5(f.frame_length)
        : align17k5(Number(f.duration_sec || 5) * fpsVal);
      const effSec = Number((effFrames / fpsVal).toFixed(2));
      const durPresets = [3, 5, 8, 10];

      return `
        <div class="param-group">
          <div class="group-title">主要参数</div>

          ${renderResolutionAndRatioFields(modelId, f, MINIMAX_RESOLUTIONS, MINIMAX_ASPECT_RATIOS, rw, rh, 32)}

          <div class="field">
            <div class="field-head">
              <span class="field-label">视频时长</span>
              <span class="field-val" id="h3FramePreview">${esc(effSec)}s · ${effFrames} 帧</span>
            </div>
            <div class="chip-group">
              ${durPresets.map((sec) => `<button type="button" class="chip-btn tabular ${f.lengthMode === "duration" && Number(f.duration_sec) === sec ? "active" : ""}" data-action="h3-dur-preset" data-val="${sec}">${sec} 秒</button>`).join("")}
            </div>
            <div class="field-hint">自动按 ${fpsVal} fps 对齐至 17k+5 网格。</div>
          </div>

          ${renderM3Switch("4 步极速 Turbo LoRA", "推荐开启（4 步生成）；关闭为 20 步标准模式", "use_turbo_lora", f.use_turbo_lora)}
          ${renderM3Switch("原生双声道音频", "同步生成与画面匹配的环境音效与对白", "enable_audio", f.enable_audio)}
        </div>

        <details class="adv-group">
          <summary><span>次要参数（已设推荐默认值）</span>${advToggleLabel()}</summary>
          <div class="adv-body">
            <div class="field">
              <span class="field-label">输出封装格式</span>
              <div class="chip-group">
                ${["mp4", "webm"].map((fmt) => `<button type="button" class="chip-btn mono ${f.output_format === fmt ? "active" : ""}" data-chip-bind="output_format:${fmt}">${fmt.toUpperCase()}</button>`).join("")}
              </div>
            </div>
            <div class="field">
              <div class="field-head">
                <span class="field-label">自定义宽高（32 倍数）</span>
                <button type="button" class="btn sm ghost ${f.customSize ? "" : "hidden"}" data-action="reset-preset-size">恢复标准</button>
              </div>
              <div class="grid-2">
                <input class="input mono" type="number" min="256" max="1920" step="32" value="${rw}" data-custom-dim="width" />
                <input class="input mono" type="number" min="256" max="1920" step="32" value="${rh}" data-custom-dim="height" />
              </div>
              <div class="field-hint">手动修改后将覆盖清晰度与比例映射（256..1920 px）。</div>
            </div>
            <div class="field">
              <div class="field-head">
                <span class="field-label">时长 / 精确帧数模式</span>
                <div class="segmented">
                  <button type="button" class="seg-btn ${f.lengthMode === "duration" ? "active" : ""}" data-action="h3-len-mode" data-val="duration">秒数</button>
                  <button type="button" class="seg-btn ${f.lengthMode === "frames" ? "active" : ""}" data-action="h3-len-mode" data-val="frames">帧数</button>
                </div>
              </div>
              ${
                f.lengthMode === "duration"
                  ? renderSliderField("自定义秒数", "duration_sec", f.duration_sec, 0.5, 30, 0.5, "float", "支持 0.5..30 秒；日常建议 3–10 秒更省显存。")
                  : renderSliderField("精确帧数", "frame_length", f.frame_length, 5, 719, 17, "int", "按 17k+5 网格步进（合法上限 719 帧）。")
              }
            </div>
            ${renderCompactImageUploader("首帧（URL / Base64 备用）", "默认可在左下角直接点上传或拖入图片", "first_frame", f.first_frame)}
            ${renderCompactImageUploader("尾帧（URL / Base64 备用）", "配合首帧做起止关键帧过渡", "last_frame", f.last_frame)}
            ${renderSliderField("LoRA 强度", "lora_strength", f.lora_strength, 0, 1.5, 0.05, "float", "", !f.use_turbo_lora)}
            ${renderSliderField("去噪强度 denoise", "denoise", f.denoise, 0.05, 1, 0.05, "float")}
            <div class="grid-2">
              <div class="field">
                <span class="field-label">帧率 fps</span>
                <input class="input mono" type="number" min="8" max="60" step="any" value="${f.fps}" data-bind="fps" data-type="float" />
              </div>
              <div class="field">
                <span class="field-label">步数 steps</span>
                <input class="input mono" type="number" min="1" max="100" placeholder="${f.use_turbo_lora ? "默认 4" : "默认 20"}" value="${esc(f.steps)}" data-bind="steps" data-type="opt-int" />
              </div>
            </div>
            <div class="field">
              <span class="field-label">采样器 sampler_name</span>
              <select class="select mono" data-bind="sampler_name">${renderSelectOptions(MINIMAX_SAMPLERS, f.sampler_name)}</select>
            </div>
            <div class="field">
              <span class="field-label">调度器 scheduler</span>
              <select class="select mono" data-bind="scheduler">${renderSelectOptions(MINIMAX_SCHEDULERS, f.scheduler)}</select>
            </div>
            <div class="field">
              <span class="field-label">随机种子 seed</span>
              <input class="input mono" type="number" min="0" max="281474976710655" placeholder="留空自动随机" value="${esc(f.seed)}" data-bind="seed" data-type="opt-int" />
            </div>
          </div>
        </details>
      `;
    }

    if (modelId === "flux3_klein") {
      const [rw, rh] = resolveFlux3Size(f.aspect_ratio, f.resolution, f.customSize, f.width, f.height);
      const refsHtml = f.refs.map((ref, idx) => `
        <div class="sub-card">
          <div class="field-head">
            <span class="mono" style="font-size:12px;color:var(--accent)">&lt;ref_image_${idx}&gt;</span>
            <div class="row-inline">
              <div class="segmented">
                <button type="button" class="seg-btn ${ref.mode === "file" ? "active" : ""}" data-ref-mode="${idx}:file">本地</button>
                <button type="button" class="seg-btn ${ref.mode === "url" ? "active" : ""}" data-ref-mode="${idx}:url">URL</button>
                <button type="button" class="seg-btn ${ref.mode === "base64" ? "active" : ""}" data-ref-mode="${idx}:base64">B64</button>
              </div>
              <button type="button" class="icon-btn danger" data-ref-del="${idx}">×</button>
            </div>
          </div>
          ${
            ref.mode === "file"
              ? ref.file
                ? `<div class="attach-chip" style="max-width:100%">
                     ${ref.previewUrl ? `<img class="attach-thumb" src="${esc(ref.previewUrl)}" alt="" />` : `<span class="attach-file-icon">${fileAddIconSvg(16)}</span>`}
                     <div class="attach-meta" style="flex:1">
                       <span class="attach-name">${esc(ref.file.name)}</span>
                       <span class="attach-sub">${esc(fmtSize(ref.file.size))}</span>
                     </div>
                   </div>`
                : `<label class="upload-dropcard compact">
                     <input class="sr-file-input" type="file" accept="image/*" data-ref-file="${idx}" />
                     <span class="upload-icon-circle">${fileAddIconSvg(15)}</span>
                     <div class="upload-copy"><div class="upload-title" style="font-size:12.5px">选择参考图</div></div>
                   </label>`
              : ref.mode === "url"
              ? `<input class="input mono" type="url" placeholder="https://..." value="${esc(ref.url)}" data-ref-url="${idx}" />`
              : `<textarea class="textarea mono" rows="2" placeholder="data:image/png;base64,..." data-ref-b64="${idx}">${esc(ref.base64)}</textarea>`
          }
        </div>
      `).join("");

      const boxesHtml = f.layout_boxes.map((box, idx) => {
        const btype = box.boxType || "bbox";
        return `
        <div class="bbox-row">
          <input class="input mono" placeholder="id" maxlength="64" value="${esc(box.id)}" data-box-id="${idx}" />
          <select class="select mono bbox-type" data-box-type="${idx}" title="边界框类型">
            <option value="bbox" ${btype === "bbox" ? "selected" : ""}>bbox</option>
            <option value="src_bbox" ${btype === "src_bbox" ? "selected" : ""}>src_bbox</option>
            <option value="tgt_bbox" ${btype === "tgt_bbox" ? "selected" : ""}>tgt_bbox</option>
          </select>
          <input class="input mono" placeholder="y1,x1,y2,x2" value="${esc(box.bboxStr)}" data-box-coords="${idx}" />
          <button type="button" class="icon-btn danger" data-box-del="${idx}">×</button>
          <input class="input bbox-desc" placeholder="区域描述（可选，≤500 字）" maxlength="500" value="${esc(box.desc)}" data-box-desc="${idx}" />
        </div>
      `;
      }).join("");

      return `
        <div class="param-group">
          <div class="group-title">主要参数</div>

          ${renderResolutionAndRatioFields(modelId, f, FLUX3_RESOLUTIONS, FLUX3_ASPECT_RATIOS, rw, rh, 16)}

          <div class="field">
            <span class="field-label">生成张数</span>
            <div class="chip-group">
              ${[1, 2, 3, 4].map((n) => `<button type="button" class="chip-btn tabular ${f.num_images === n ? "active" : ""}" data-chip-bind="num_images:${n}" data-chip-type="int">${n} 张</button>`).join("")}
            </div>
          </div>

          <div class="field">
            <span class="field-label">输出格式</span>
            <div class="chip-group">
              ${["png", "webp", "jpeg"].map((fmt) => `<button type="button" class="chip-btn mono ${f.output_format === fmt ? "active" : ""}" data-chip-bind="output_format:${fmt}">${fmt.toUpperCase()}</button>`).join("")}
            </div>
          </div>
        </div>

        <details class="adv-group">
          <summary><span>次要参数（已设推荐默认值）</span>${advToggleLabel()}</summary>
          <div class="adv-body">
            <div class="field">
              <div class="field-head">
                <span class="field-label">自定义宽高（16 倍数，最高 4096）</span>
                <button type="button" class="btn sm ghost ${f.customSize ? "" : "hidden"}" data-action="reset-preset-size">恢复标准</button>
              </div>
              <div class="grid-2">
                <input class="input mono" type="number" min="256" max="4096" step="16" value="${rw}" data-custom-dim="width" />
                <input class="input mono" type="number" min="256" max="4096" step="16" value="${rh}" data-custom-dim="height" />
              </div>
            </div>
            ${renderSliderField("采样步数（默认 16）", "num_inference_steps", f.num_inference_steps, 1, 50, 1, "int")}
            ${renderSliderField("文本编码长度 max_sequence_length", "max_sequence_length", f.max_sequence_length, 128, 1024, 64, "int", "Qwen3-VL 文本编码最大 Token 长度（默认 512）。")}
            ${renderSliderField("编码质量 quality", "output_quality", f.output_quality, 1, 100, 1, "int")}
            <div class="field">
              <span class="field-label">随机种子 seed</span>
              <input class="input mono" type="number" min="0" max="2147483647" placeholder="留空自动随机" value="${esc(f.seed)}" data-bind="seed" data-type="opt-int" />
            </div>
            ${renderM3Switch("同步等待返回 sync", "控制台默认关闭走异步队列防超时（REST 默认 false）", "sync", f.sync)}
            <div class="field">
              <div class="field-head">
                <span class="field-label">参考图 URL / Base64 (${f.refs.length}/10)</span>
                <button type="button" class="btn sm tonal" data-action="flux-add-ref" ${f.refs.length >= 10 ? "disabled" : ""}>+ 添加 URL</button>
              </div>
              <div class="list-stack">${refsHtml || `<div class="field-hint">本地图片可直接在左下角点“上传参考图”或拖入。</div>`}</div>
            </div>
            <div class="field">
              <div class="field-head">
                <span class="field-label">空间布局框 layout_boxes (${f.layout_boxes.length}/32)</span>
                <button type="button" class="btn sm tonal" data-action="flux-add-box" ${f.layout_boxes.length >= 32 ? "disabled" : ""}>+ 区域</button>
              </div>
              <div class="field-hint">0~1000 归一化整数坐标 [y1, x1, y2, x2]，支持 bbox / src_bbox / tgt_bbox。</div>
              <div class="list-stack">${boxesHtml}</div>
            </div>
          </div>
        </details>
      `;
    }

    if (modelId === "hy_mt3") {
      const glossaryHtml = f.glossary.map((item, idx) => `
        <div class="kv-row">
          <input class="input" placeholder="原术语" value="${esc(item.k)}" data-gloss-k="${idx}" />
          <input class="input" placeholder="指定译法" value="${esc(item.v)}" data-gloss-v="${idx}" />
          <button type="button" class="icon-btn danger" data-gloss-del="${idx}">×</button>
        </div>
      `).join("");

      const activeFmtInfo = HY_MT3_FORMATS.find(([k]) => k === f.format_type) || HY_MT3_FORMATS[0];

      return `
        <div class="param-group">
          <div class="group-title">主要参数</div>
          <div class="field">
            <span class="field-label">结构锁定格式 format_type</span>
            <div class="chip-group">
              ${HY_MT3_FORMATS.map(([code, lbl]) => `<button type="button" class="chip-btn ${f.format_type === code ? "active" : ""}" data-chip-bind="format_type:${code}">${esc(lbl)}</button>`).join("")}
            </div>
            <div class="field-hint">${esc(activeFmtInfo[2])}。</div>
          </div>
          <div class="field">
            <div class="field-head">
              <span class="field-label">术语表锁定（选填）</span>
              <button type="button" class="btn sm tonal" data-action="mt-add-gloss">+ 词条</button>
            </div>
            <div class="list-stack">${glossaryHtml || `<div class="field-hint">固定专有名词译法，避免长文前后不一致。</div>`}</div>
          </div>
        </div>

        <details class="adv-group">
          <summary><span>次要参数（已设推荐默认值）</span>${advToggleLabel()}</summary>
          <div class="adv-body">
            <div class="field">
              <span class="field-label">背景上下文 context</span>
              <textarea class="textarea" rows="2" maxlength="4000" placeholder="可选背景设定、人物关系或前文语境（≤4000 字）" data-bind="context">${esc(f.context)}</textarea>
            </div>
            ${renderSliderField("Temperature（默认 0.2）", "temperature", f.temperature, 0, 2, 0.05, "float", "设为 0 启用确定性贪婪解码。")}
            ${renderSliderField("Top P（默认 0.6）", "top_p", f.top_p, 0.01, 1, 0.01, "float")}
            ${renderSliderField("重复惩罚（默认 1.05）", "repetition_penalty", f.repetition_penalty, 1, 2, 0.05, "float")}
            <div class="grid-2">
              <div class="field">
                <span class="field-label">Top K</span>
                <input class="input mono" type="number" min="0" max="100" value="${f.top_k}" data-bind="top_k" data-type="int" />
              </div>
              <div class="field">
                <span class="field-label">Max Tokens</span>
                <input class="input mono" type="number" min="16" max="8192" step="64" value="${f.max_new_tokens}" data-bind="max_new_tokens" data-type="int" />
              </div>
            </div>
            ${renderM3Switch("同步返回 sync", "控制台默认关闭走异步队列防超时（直调 REST API 默认 true）", "sync", f.sync)}
          </div>
        </details>
      `;
    }

    if (modelId === "qwen3_asr") {
      return `
        <div class="param-group">
          <div class="group-title">主要参数</div>
          <div class="field">
            <span class="field-label">识别语言 / 中文方言</span>
            <select class="select" data-bind="language">
              <option value="auto" ${f.language === "auto" ? "selected" : ""}>自动检测 (auto)</option>
              <optgroup label="30 种核心语言">${renderSelectOptions(QWEN3_ASR_CORE_LANGS, f.language)}</optgroup>
              <optgroup label="22 种中文方言">${renderSelectOptions(QWEN3_ASR_DIALECTS, f.language)}</optgroup>
            </select>
          </div>
          <div class="field">
            <span class="field-label">返回格式</span>
            <div class="chip-group">
              ${["json", "text", "srt", "vtt"].map((fmt) => `<button type="button" class="chip-btn mono ${f.response_format === fmt ? "active" : ""}" data-chip-bind="response_format:${fmt}">${fmt.toUpperCase()}</button>`).join("")}
            </div>
          </div>
          ${renderM3Switch("输出逐词时间戳", "选择 SRT / VTT 时自动开启 ForcedAligner 对齐", "with_timestamps", f.with_timestamps)}
        </div>

        <details class="adv-group">
          <summary><span>次要参数（已设推荐默认值）</span>${advToggleLabel()}</summary>
          <div class="adv-body">
            <div class="field">
              <span class="field-label">领域热词 / 上下文 context</span>
              <textarea class="textarea" rows="2" maxlength="2000" placeholder="可选填入专业术语、人名、产品名以提升识别准确率（≤2000 字）" data-bind="context">${esc(f.context)}</textarea>
            </div>
            <div class="field">
              <span class="field-label">最大解码 Token（默认 1024）</span>
              <input class="input mono" type="number" min="64" max="8192" step="64" value="${f.max_new_tokens}" data-bind="max_new_tokens" data-type="int" />
            </div>
            <div class="field">
              <span class="field-label">推理微批大小（默认 32）</span>
              <input class="input mono" type="number" min="1" max="128" value="${f.max_inference_batch_size}" data-bind="max_inference_batch_size" data-type="int" />
            </div>
            ${renderM3Switch("同步返回 sync", "控制台默认关闭走异步队列防超时（直调 REST API 默认 true）", "sync", f.sync)}
          </div>
        </details>
      `;
    }

    if (modelId === "qwen3_aligner") {
      return `
        <div class="param-group">
          <div class="group-title">主要参数</div>
          <div class="field">
            <span class="field-label">对齐语言（官方 11 语种）</span>
            <select class="select" data-bind="language">${renderSelectOptions(QWEN3_ALIGNER_LANGS, f.language)}</select>
          </div>
          <div class="field">
            <span class="field-label">时间轴粒度</span>
            <div class="chip-group">
              <button type="button" class="chip-btn ${f.granularity === "word" ? "active" : ""}" data-chip-bind="granularity:word">词级 / 原生</button>
              <button type="button" class="chip-btn ${f.granularity === "char" ? "active" : ""}" data-chip-bind="granularity:char">字级细分</button>
            </div>
          </div>
          <div class="field">
            <span class="field-label">返回格式</span>
            <div class="chip-group">
              ${["json", "srt", "vtt"].map((fmt) => `<button type="button" class="chip-btn mono ${f.response_format === fmt ? "active" : ""}" data-chip-bind="response_format:${fmt}">${fmt.toUpperCase()}</button>`).join("")}
            </div>
          </div>
        </div>

        <details class="adv-group">
          <summary><span>次要参数（已设推荐默认值）</span>${advToggleLabel()}</summary>
          <div class="adv-body">
            ${renderM3Switch("同步返回 sync", "控制台默认关闭走异步队列防超时（直调 REST API 默认 true）", "sync", f.sync)}
          </div>
        </details>
      `;
    }

    const lossy = f.output_format === "mp3" || f.output_format === "m4a";
    return `
      <div class="param-group">
        <div class="group-title">主要参数</div>
        <div class="field">
          <span class="field-label">输出音频格式</span>
          <div class="chip-group">
            ${["wav", "flac", "mp3", "m4a"].map((fmt) => `<button type="button" class="chip-btn mono ${f.output_format === fmt ? "active" : ""}" data-chip-bind="output_format:${fmt}">${fmt.toUpperCase()}</button>`).join("")}
          </div>
        </div>
        <div class="field">
          <span class="field-label">导出音轨</span>
          <div class="chip-group">
            <button type="button" class="chip-btn ${f.output_single_stem === "" ? "active" : ""}" data-chip-bind="output_single_stem:">双轨全出</button>
            <button type="button" class="chip-btn ${f.output_single_stem === "Vocals" ? "active" : ""}" data-chip-bind="output_single_stem:Vocals">仅人声</button>
            <button type="button" class="chip-btn ${f.output_single_stem === "Instrumental" ? "active" : ""}" data-chip-bind="output_single_stem:Instrumental">仅伴奏</button>
          </div>
        </div>
      </div>

      <details class="adv-group">
        <summary><span>次要参数（已设推荐默认值）</span>${advToggleLabel()}</summary>
        <div class="adv-body">
          <div class="grid-2">
            <div class="field">
              <span class="field-label">采样率 Hz</span>
              <input class="input mono" type="number" min="8000" max="192000" step="100" value="${f.sample_rate}" data-bind="sample_rate" data-type="int" />
            </div>
            <div class="field">
              <span class="field-label">比特率</span>
              <select class="select mono" data-bind="bitrate" ${lossy ? "" : "disabled"}>${renderSelectOptions(["128k", "192k", "256k", "320k"], f.bitrate)}</select>
            </div>
          </div>
          ${renderM3Switch("同步返回 sync", "控制台默认关闭走异步队列防超时（REST 默认 false）", "sync", f.sync)}
          ${renderM3Switch("GPU 混合精度加速 use_autocast", "L4/A100 推理提速，无 CUDA 自动降级关闭", "use_autocast", f.use_autocast)}
          ${renderM3Switch("长音频流式写盘 use_soundfile", "处理 10 分钟以上整轨时防止内存溢出 OOM", "use_soundfile", f.use_soundfile)}
          ${renderSliderField("峰值归一化（默认 0.9）", "normalization_threshold", f.normalization_threshold, 0.1, 1, 0.05, "float")}
          ${renderSliderField("低音量放大（默认 0）", "amplification_threshold", f.amplification_threshold, 0, 1, 0.05, "float")}
          ${renderSliderField("切片重叠 overlap（默认 8）", "overlap", f.overlap, 2, 50, 1, "int", "越大分离越细腻，耗时同步增加。")}
          ${renderSliderField("临时移调 pitch_shift", "pitch_shift", f.pitch_shift, -12, 12, 1, "int", "单位：半音（-12 ~ +12）。")}
          <div class="grid-2">
            <div class="field">
              <span class="field-label">segment_size</span>
              <input class="input mono" type="number" min="32" max="1024" step="32" value="${f.segment_size}" data-bind="segment_size" data-type="int" />
            </div>
            <div class="field">
              <span class="field-label">batch_size</span>
              <input class="input mono" type="number" min="1" max="16" value="${f.batch_size}" data-bind="batch_size" data-type="int" />
            </div>
          </div>
          ${renderM3Switch("频谱反相 invert_using_spec", "以频谱差值计算伴奏副轨", "invert_using_spec", f.invert_using_spec)}
          ${renderM3Switch("覆盖模型默认切片尺寸", "", "override_model_segment_size", f.override_model_segment_size)}
        </div>
      </details>
    `;
  }

  /* ================= 载荷构建（与后端 Schema 100% 严丝合缝） ================= */
  function buildRequestBundle(modelId, forCode = false) {
    const f = appState.forms[modelId];
    const payload = {};
    const files = [];
    let isAsync = false;

    if (modelId === "minimax_h3") {
      isAsync = true;
      payload.prompt = f.prompt.trim() || (forCode ? "A cinematic tracking shot of a sports car at night." : "");
      if (f.customSize) {
        payload.width = align32(f.width);
        payload.height = align32(f.height);
      } else {
        payload.aspect_ratio = f.aspect_ratio;
        payload.resolution = f.resolution;
      }
      if (f.lengthMode === "frames") payload.frame_length = align17k5(f.frame_length);
      else payload.duration_sec = Number(f.duration_sec);
      payload.fps = Number(f.fps);
      payload.use_turbo_lora = Boolean(f.use_turbo_lora);
      payload.lora_strength = Number(f.lora_strength);
      if (f.steps !== "" && f.steps !== null) payload.steps = Number(f.steps);
      payload.sampler_name = f.sampler_name;
      payload.scheduler = f.scheduler;
      payload.denoise = Number(f.denoise);
      if (f.seed !== "" && f.seed !== null) payload.seed = Number(f.seed);
      payload.enable_audio = Boolean(f.enable_audio);
      payload.output_format = f.output_format;

      if (f.first_frame.mode === "file" && f.first_frame.file) {
        files.push({ field: "first_frame_file", file: f.first_frame.file, filename: f.first_frame.file.name });
      } else if (f.first_frame.mode === "url" && f.first_frame.url.trim()) {
        payload.first_frame = f.first_frame.url.trim();
      } else if (f.first_frame.mode === "base64" && f.first_frame.base64.trim()) {
        payload.first_frame = f.first_frame.base64.trim();
      }

      if (f.last_frame.mode === "file" && f.last_frame.file) {
        files.push({ field: "last_frame_file", file: f.last_frame.file, filename: f.last_frame.file.name });
      } else if (f.last_frame.mode === "url" && f.last_frame.url.trim()) {
        payload.last_frame = f.last_frame.url.trim();
      } else if (f.last_frame.mode === "base64" && f.last_frame.base64.trim()) {
        payload.last_frame = f.last_frame.base64.trim();
      }
    } else if (modelId === "flux3_klein") {
      isAsync = !f.sync;
      payload.prompt = f.prompt.trim() || (forCode ? "Editorial portrait under neon rain, 85mm lens." : "");
      if (f.customSize) {
        payload.width = align16(f.width);
        payload.height = align16(f.height);
      } else {
        payload.aspect_ratio = f.aspect_ratio;
        payload.resolution = f.resolution;
      }
      payload.num_inference_steps = Number(f.num_inference_steps);
      payload.max_sequence_length = Number(f.max_sequence_length);
      payload.num_images = Number(f.num_images);
      if (f.seed !== "" && f.seed !== null) payload.seed = Number(f.seed);
      payload.output_format = f.output_format;
      payload.output_quality = Number(f.output_quality);
      payload.sync = Boolean(f.sync);

      const refStrs = [];
      f.refs.forEach((ref) => {
        if (ref.mode === "file" && ref.file) files.push({ field: "reference_files", file: ref.file, filename: ref.file.name });
        else if (ref.mode === "url" && ref.url.trim()) refStrs.push(ref.url.trim());
        else if (ref.mode === "base64" && ref.base64.trim()) refStrs.push(ref.base64.trim());
      });
      if (refStrs.length > 0) payload.reference_images = refStrs;

      const parsedBoxes = [];
      f.layout_boxes.forEach((b) => {
        if (!b.id.trim()) return;
        const nums = parseLayoutBoxCoords(b.bboxStr);
        if (nums) {
          const btype = ["bbox", "src_bbox", "tgt_bbox"].includes(b.boxType) ? b.boxType : "bbox";
          const obj = { id: b.id.trim(), [btype]: nums };
          if (b.desc.trim()) obj.desc = b.desc.trim();
          parsedBoxes.push(obj);
        }
      });
      if (parsedBoxes.length > 0) payload.layout_boxes = parsedBoxes;
    } else if (modelId === "hy_mt3") {
      isAsync = !f.sync;
      if (f.batchMode) payload.texts = f.textsRaw.split("\n");
      else payload.text = f.text || (forCode ? "Hello world." : "");
      if (f.source_lang) payload.source_lang = f.source_lang;
      payload.target_lang = f.target_lang;
      payload.format_type = f.format_type;
      const gloss = {};
      f.glossary.forEach((g) => { if (g.k.trim() && g.v.trim()) gloss[g.k.trim()] = g.v.trim(); });
      if (Object.keys(gloss).length > 0) payload.glossary = gloss;
      if (f.context.trim()) payload.context = f.context.trim();
      payload.temperature = Number(f.temperature);
      payload.top_p = Number(f.top_p);
      payload.top_k = Number(f.top_k);
      payload.repetition_penalty = Number(f.repetition_penalty);
      payload.max_new_tokens = Number(f.max_new_tokens);
      payload.sync = Boolean(f.sync);
    } else if (modelId === "qwen3_asr") {
      isAsync = !f.sync;
      attachAudioInput(f.audio, payload, files, forCode);
      payload.language = f.language;
      if (f.context.trim()) payload.context = f.context.trim();
      payload.with_timestamps = Boolean(f.with_timestamps);
      payload.max_new_tokens = Number(f.max_new_tokens);
      payload.max_inference_batch_size = Number(f.max_inference_batch_size);
      payload.response_format = f.response_format;
      payload.sync = Boolean(f.sync);
    } else if (modelId === "qwen3_aligner") {
      isAsync = !f.sync;
      attachAudioInput(f.audio, payload, files, forCode);
      payload.text = f.text || (forCode ? "已知台词示例文本" : "");
      payload.language = f.language;
      payload.granularity = f.granularity;
      payload.response_format = f.response_format;
      payload.sync = Boolean(f.sync);
    } else if (modelId === "bs_roformer") {
      isAsync = !f.sync;
      attachAudioInput(f.audio, payload, files, forCode);
      payload.output_format = f.output_format;
      if (f.output_format === "mp3" || f.output_format === "m4a") payload.bitrate = f.bitrate;
      payload.sample_rate = Number(f.sample_rate);
      if (f.output_single_stem) payload.output_single_stem = f.output_single_stem;
      payload.normalization_threshold = Number(f.normalization_threshold);
      payload.amplification_threshold = Number(f.amplification_threshold);
      payload.invert_using_spec = Boolean(f.invert_using_spec);
      payload.use_autocast = Boolean(f.use_autocast);
      payload.use_soundfile = Boolean(f.use_soundfile);
      payload.mdxc_params = {
        segment_size: Number(f.segment_size),
        override_model_segment_size: Boolean(f.override_model_segment_size),
        overlap: Number(f.overlap),
        batch_size: Number(f.batch_size),
        pitch_shift: Number(f.pitch_shift),
      };
      payload.sync = Boolean(f.sync);
    }
    return { payload, files, isAsync };
  }

  function attachAudioInput(mediaObj, payload, files, forCode) {
    if (mediaObj.mode === "file") {
      if (mediaObj.file) files.push({ field: "file", file: mediaObj.file, filename: mediaObj.file.name });
      else if (forCode) files.push({ field: "file", file: null, filename: "audio.wav", placeholder: true });
    } else if (mediaObj.mode === "url") {
      const u = mediaObj.url.trim();
      if (u) payload.audio_url = u;
      else if (forCode) payload.audio_url = "https://example.com/audio.wav";
    } else {
      const b = mediaObj.base64.trim();
      if (b) payload.audio_base64 = b;
      else if (forCode) payload.audio_base64 = "data:audio/wav;base64,...";
    }
  }

  /* ================= 工作台结构渲染：三类常规产品模式 ================= */
  function buildTranslateStageHtml() {
    const f = appState.forms.hy_mt3;
    const spec = MODELS.hy_mt3;
    const fmtMeta = HY_MT3_FORMATS.find(([k]) => k === f.format_type) || HY_MT3_FORMATS[0];
    const srcText = f.batchMode ? f.textsRaw : f.text;
    const statLabel = f.batchMode
      ? `${srcText ? srcText.split("\n").length : 0} 行`
      : `${srcText.length} 字符`;

    return `
      <div class="translate-shell">
        <div class="translate-bar">
          <div class="translate-lang-pair">
            <select class="select" data-bind="source_lang" title="源语言">
              <option value="" ${f.source_lang === "" ? "selected" : ""}>自动检测源语言</option>
              ${renderSelectOptions(HY_MT3_LANGS, f.source_lang)}
            </select>
            <button type="button" class="btn sm tonal" data-action="mt-swap" ${f.source_lang ? "" : "disabled"} title="互换源语言与目标语言">互换</button>
            <select class="select" data-bind="target_lang" title="目标语言">
              ${renderSelectOptions(HY_MT3_LANGS, f.target_lang)}
            </select>
          </div>
          <div class="row-inline">
            <div class="segmented">
              <button type="button" class="seg-btn ${!f.batchMode ? "active" : ""}" data-action="mt-mode" data-val="single">单条文本</button>
              <button type="button" class="seg-btn ${f.batchMode ? "active" : ""}" data-action="mt-mode" data-val="batch">批量字幕</button>
            </div>
          </div>
        </div>

        <div class="translate-grid">
          <div class="translate-pane source">
            <div class="translate-pane-head">
              <div class="row-inline">
                <span class="field-label">${f.batchMode ? "批量原文（每行一条）" : "源文本"}</span>
                ${f.format_type !== "plain" ? `<span class="badge accent">${esc(fmtMeta[1])} 锁定</span>` : ""}
              </div>
              <button type="button" class="btn sm ghost" data-action="mt-clear">清空</button>
            </div>
            ${
              !f.batchMode
                ? `<textarea class="translate-textarea" placeholder="在此输入或粘贴待翻译内容..." data-bind="text">${esc(f.text)}</textarea>`
                : `<textarea class="translate-textarea" placeholder="每行一条字幕或段落，空行自动原样保留..." data-bind="textsRaw">${esc(f.textsRaw)}</textarea>`
            }
            <div class="translate-pane-foot">
              <div class="row-inline">
                <span class="field-hint tabular" id="mtCharStat">${esc(statLabel)}</span>
                ${spec.starters.map(([lbl], idx) => `<button type="button" class="chip-btn" data-mt-starter="${idx}">${esc(lbl)}</button>`).join("")}
              </div>
              <button type="button" class="btn primary" id="btnRunModel">${esc(spec.actionLabel)}</button>
            </div>
          </div>

          <div class="translate-pane target">
            <div class="translate-pane-head">
              <div class="row-inline" id="mtOutputHeadMeta">
                <span class="field-label">译文</span>
              </div>
              <button type="button" class="btn sm ghost" id="btnMtCopyTop">复制译文</button>
            </div>
            <div class="translate-output-body" id="mtOutputBody"></div>
          </div>
        </div>
      </div>
    `;
  }

  function buildAudioFlowStageHtml(modelId) {
    const f = appState.forms[modelId];
    const spec = MODELS[modelId];
    const alignerInput = modelId === "qwen3_aligner"
      ? `
        <div class="audio-aligner-box">
          <span class="field-label">待对齐台词 / 歌词原文（必填）</span>
          <textarea maxlength="20000" placeholder="粘贴与上方音视频对应的已知文本，模型将严格保持原词输出毫秒级时间轴（≤20000 字）..." data-bind="text">${esc(f.text)}</textarea>
        </div>
      `
      : "";

    const footHint = modelId === "bs_roformer"
      ? "分离完成后自动展示纯人声与纯伴奏在线播放器"
      : modelId === "qwen3_asr"
      ? `当前语种：${f.language === "auto" ? "自动检测" : f.language} · 返回格式：${f.response_format.toUpperCase()}`
      : `当前语言：${f.language} · 粒度：${f.granularity === "char" ? "字级细分" : "词级"}`;

    return `
      <div class="audio-flow-shell">
        <div class="audio-input-card" id="audioInputCard">
          ${renderStageAudioUploader(f.audio, "audio")}
          ${alignerInput}
          <div class="composer-bar" style="margin-top:2px">
            <span class="field-hint">${esc(footHint)}</span>
            <button type="button" class="btn primary" id="btnRunModel">${esc(spec.actionLabel)}</button>
          </div>
        </div>
        <div id="audioOutputRoot"></div>
      </div>
    `;
  }

  function updateWorkspaceStatusBadge(modelId) {
    const meta = appState.modelsMeta[modelId];
    const badgesEl = $("wsStatusBadges");
    const ctrlEl = $("wsResourceControls");
    if (badgesEl) {
      if (!meta) {
        badgesEl.innerHTML = `<span class="badge">检测中</span>`;
      } else {
        const inVram = Boolean(meta.in_vram || meta.resident);
        const inRam = Boolean(meta.in_ram) && !inVram;
        const driveReady = meta.drive_ready !== undefined ? Boolean(meta.drive_ready) : Boolean(meta.disk_ready);
        const needsDiskSync = Boolean(meta.needs_disk_sync);
        const localDiskReady = meta.local_disk_ready === true;
        const sync = (appState.diskOps && appState.diskOps[modelId]) || meta.disk_sync || null;
        const isSyncing = Boolean(sync && sync.status === "running");
        const devDetail = meta.device_detail || "";
        const list = [];
        list.push(residencyWarning(meta));
        if (inVram) {
          const vb = formatVramBadgeLabel(devDetail, meta.evidence);
          list.push(`<span class="badge ok" title="${esc(vb.tip)}">${esc(vb.label)}${devDetail && devDetail !== "unloaded" ? ` · ${esc(devDetail)}` : ""}</span>`);
        } else if (inRam) {
          list.push(`<span class="badge accent" title="真实物理位置: ${esc(devDetail || "cpu:ram")}">内存常驻${devDetail && devDetail !== "unloaded" ? ` · ${esc(devDetail)}` : ""}</span>`);
        } else if (isSyncing) {
          const pct = Math.round(Number(sync.progress_pct || 0));
          const spd = Number(sync.speed_mb_s || 0) > 0 ? ` · ${Number(sync.speed_mb_s).toFixed(0)} MB/s` : "";
          list.push(`<span class="badge warn">拉取磁盘 ${pct}%${esc(spd)}</span>`);
        } else if (!driveReady) {
          list.push(`<span class="badge">${meta.drive_checked === false ? "云盘待检查" : "云盘待挂载"}</span>`);
        } else if (needsDiskSync && !localDiskReady) {
          list.push(`<span class="badge warn">未拉取到本地磁盘</span>`);
        } else {
          list.push(`<span class="badge accent">本地磁盘就绪</span>`);
        }
        badgesEl.innerHTML = list.join("");
      }
    }
    if (ctrlEl) {
      ctrlEl.innerHTML = buildModelResourceControlsHtml(modelId, meta || {});
      bindResourceControlEvents(ctrlEl);
    }
    const bannerEl = $("wsProgressBanner");
    if (bannerEl) {
      const sync = (appState.diskOps && appState.diskOps[modelId]) || (meta && meta.disk_sync) || null;
      const op = appState.resourceOp;
      const showInBanner =
        (sync && (sync.status === "running" || sync.status === "failed")) ||
        Boolean(op && op.status === "running" && op.model === modelId);
      const html = showInBanner ? renderModelProgressBarHtml(modelId, meta || {}) : "";
      if (html) {
        bannerEl.innerHTML = html;
        bannerEl.classList.remove("hidden");
      } else {
        bannerEl.innerHTML = "";
        bannerEl.classList.add("hidden");
      }
    }
  }

  function renderModelWorkspace(modelId) {
    const spec = MODELS[modelId];
    $("wsLogo").src = spec.logo;
    $("wsLogo").alt = spec.shortName;
    $("wsTitle").textContent = spec.shortName;
    $("wsDesc").textContent = spec.summary;
    $("wsEndpointFull").textContent = `${appState.origin}${spec.endpoint}`;
    $("wsContentTypeHint").textContent = spec.contentTypeHint;
    $("wsRespModeHint").textContent = spec.respModeHint;
    $("wsRepoHint").textContent = spec.repo;
    updateWorkspaceStatusBadge(modelId);

    $("wsSettingsCol").classList.toggle("collapsed", !appState.settingsOpen);
    $("btnToggleSettings").classList.toggle("active", appState.settingsOpen);

    const prevOpen = $("wsSettingsRoot").querySelector("details.adv-group")?.open || false;
    const stageCol = $("wsStageCol");
    const dock = $("wsComposerDock");
    stageCol.classList.remove("mode-wide", "mode-flow");

    if (spec.workspaceMode === "creative") {
      dock.classList.remove("hidden");
      $("wsComposerRoot").innerHTML = buildCreativeComposerHtml(modelId);
    } else if (spec.workspaceMode === "translate") {
      stageCol.classList.add("mode-wide");
      dock.classList.add("hidden");
      $("wsComposerRoot").innerHTML = "";
      $("wsResultRoot").innerHTML = buildTranslateStageHtml();
    } else {
      stageCol.classList.add("mode-flow");
      dock.classList.add("hidden");
      $("wsComposerRoot").innerHTML = "";
      $("wsResultRoot").innerHTML = buildAudioFlowStageHtml(modelId);
    }

    $("wsSettingsRoot").innerHTML = buildSettingsHtml(modelId);
    const det = $("wsSettingsRoot").querySelector("details.adv-group");
    if (det && prevOpen) det.open = true;

    renderResultPanel(modelId);
    bindWorkspaceEvents(modelId);
    renderApiDocs(modelId);
    syncRunButtonState(modelId);
  }

  function bindDropZone(el, onFiles) {
    if (!el) return;
    ["dragenter", "dragover"].forEach((ev) => {
      el.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        el.classList.add("drag-over");
      });
    });
    ["dragleave", "drop"].forEach((ev) => {
      el.addEventListener(ev, (e) => {
        e.preventDefault();
        e.stopPropagation();
        el.classList.remove("drag-over");
      });
    });
    el.addEventListener("drop", (e) => {
      const files = e.dataTransfer && e.dataTransfer.files ? Array.from(e.dataTransfer.files) : [];
      if (files.length) onFiles(files);
    });
  }

  function bindWorkspaceEvents(modelId) {
    const scope = $("pane-result");
    const f = appState.forms[modelId];
    const spec = MODELS[modelId];

    const runBtn = $("btnRunModel");
    if (runBtn) runBtn.addEventListener("click", runCurrentModel);

    // 拖拽支持（视觉创作栏或音频流式输入卡）
    if (spec.workspaceMode === "creative") {
      bindDropZone($("wsComposerRoot"), (dropped) => {
        if (modelId === "minimax_h3") {
          f.first_frame.mode = "file";
          setMediaFile(f.first_frame, dropped[0]);
          renderModelWorkspace(modelId);
          toast(`已添加首帧：${dropped[0].name}`, "ok");
        } else if (modelId === "flux3_klein") {
          dropped.slice(0, Math.max(0, 10 - f.refs.length)).forEach((file) => {
            const item = { mode: "file", url: "", base64: "", file: null, previewUrl: "" };
            setMediaFile(item, file);
            f.refs.push(item);
          });
          renderModelWorkspace(modelId);
        }
      });
    } else if (spec.workspaceMode === "audio") {
      bindDropZone($("audioInputCard"), (dropped) => {
        f.audio.mode = "file";
        setMediaFile(f.audio, dropped[0]);
        renderModelWorkspace(modelId);
        toast(`已加载文件：${dropped[0].name}`, "ok");
      });
    }

    scope.querySelectorAll("[data-drop-target]").forEach((el) => {
      const prefix = el.dataset.dropTarget;
      bindDropZone(el, (dropped) => {
        f[prefix].mode = "file";
        setMediaFile(f[prefix], dropped[0]);
        renderModelWorkspace(modelId);
      });
    });

    scope.querySelectorAll("[data-quick-media]").forEach((inp) => {
      inp.addEventListener("change", () => {
        const prefix = inp.dataset.quickMedia;
        if (inp.files && inp.files[0]) {
          f[prefix].mode = "file";
          setMediaFile(f[prefix], inp.files[0]);
          renderModelWorkspace(modelId);
        }
      });
    });

    scope.querySelectorAll("[data-quick-flux-refs]").forEach((inp) => {
      inp.addEventListener("change", () => {
        const list = inp.files ? Array.from(inp.files) : [];
        list.slice(0, Math.max(0, 10 - f.refs.length)).forEach((file) => {
          const item = { mode: "file", url: "", base64: "", file: null, previewUrl: "" };
          setMediaFile(item, file);
          f.refs.push(item);
        });
        renderModelWorkspace(modelId);
      });
    });

    // 清除单媒体附件（同时清 file / url / base64）
    scope.querySelectorAll("[data-clear-media]").forEach((btn) => {
      btn.addEventListener("click", () => {
        clearMediaAll(f[btn.dataset.clearMedia]);
        renderModelWorkspace(modelId);
      });
    });

    // 独立清晰度按钮
    scope.querySelectorAll("[data-res-pick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        f.resolution = btn.dataset.resPick;
        f.customSize = false;
        const [w, h] = modelId === "minimax_h3"
          ? resolveMiniMaxSize(f.aspect_ratio, f.resolution, false)
          : resolveFlux3Size(f.aspect_ratio, f.resolution, false);
        f.width = w;
        f.height = h;
        renderModelWorkspace(modelId);
      });
    });

    // 独立画面比例按钮
    scope.querySelectorAll("[data-ratio-pick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        f.aspect_ratio = btn.dataset.ratioPick;
        f.customSize = false;
        const [w, h] = modelId === "minimax_h3"
          ? resolveMiniMaxSize(f.aspect_ratio, f.resolution, false)
          : resolveFlux3Size(f.aspect_ratio, f.resolution, false);
        f.width = w;
        f.height = h;
        renderModelWorkspace(modelId);
      });
    });

    // 次要参数自定义宽高（自动切换 customSize=true，不失焦且实时显现恢复标准按钮；失焦自动按倍数与上限钳位）
    scope.querySelectorAll("[data-custom-dim]").forEach((inp) => {
      inp.addEventListener("input", () => {
        const key = inp.dataset.customDim;
        const rawVal = parseInt(inp.value, 10);
        if (Number.isFinite(rawVal)) f[key] = rawVal;
        f.customSize = true;
        scope.querySelectorAll(".res-tier-btn, .ratio-btn").forEach((b) => b.classList.remove("active"));
        const resetBtn = scope.querySelector('[data-action="reset-preset-size"]');
        if (resetBtn) resetBtn.classList.remove("hidden");
        const tierBadge = $("resTierBadge");
        if (tierBadge) tierBadge.textContent = "自定义像素";
        updateDynamicUnits(modelId);
        renderCodeSnippet(modelId);
      });
      inp.addEventListener("change", () => {
        const key = inp.dataset.customDim;
        const aligned = modelId === "minimax_h3" ? align32(inp.value) : align16(inp.value);
        f[key] = aligned;
        inp.value = String(aligned);
        updateDynamicUnits(modelId);
        renderCodeSnippet(modelId);
      });
    });

    scope.querySelectorAll("[data-chip-bind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = btn.dataset.chipBind.indexOf(":");
        const key = btn.dataset.chipBind.slice(0, idx);
        const rawVal = btn.dataset.chipBind.slice(idx + 1);
        f[key] = btn.dataset.chipType === "int" ? parseInt(rawVal, 10) : rawVal;
        // ASR 选择 SRT/VTT 时同步开启时间戳开关，与后端行为一致
        if (modelId === "qwen3_asr" && key === "response_format" && (rawVal === "srt" || rawVal === "vtt")) {
          f.with_timestamps = true;
        }
        renderModelWorkspace(modelId);
      });
    });

    scope.querySelectorAll("[data-bind]").forEach((el) => {
      const key = el.dataset.bind;
      const dtype = el.dataset.type || "str";
      const evt = el.tagName === "SELECT" || el.type === "checkbox" ? "change" : "input";

      const clampByInputBounds = (num) => {
        let out = num;
        if (el.min !== "" && el.min !== undefined) {
          const lo = Number(el.min);
          if (Number.isFinite(lo)) out = Math.max(lo, out);
        }
        if (el.max !== "" && el.max !== undefined) {
          const hi = Number(el.max);
          if (Number.isFinite(hi)) out = Math.min(hi, out);
        }
        return out;
      };

      const syncPeersAndCode = () => {
        scope.querySelectorAll(`[data-bind="${key}"]`).forEach((peer) => {
          if (peer !== el && peer.type !== "checkbox") peer.value = f[key];
        });
        const valTag = scope.querySelector(`[data-slider-val="${key}"]`);
        if (valTag) valTag.textContent = String(f[key]);

        if (modelId === "minimax_h3" && key === "use_turbo_lora") {
          renderModelWorkspace(modelId);
          return;
        }
        if (modelId === "hy_mt3" && (key === "source_lang" || key === "target_lang")) {
          renderModelWorkspace(modelId);
          return;
        }
        if (modelId === "hy_mt3" && (key === "text" || key === "textsRaw")) {
          const stat = $("mtCharStat");
          if (stat) {
            const lineCnt = f.textsRaw ? f.textsRaw.split("\n").length : 0;
            stat.textContent = f.batchMode
              ? `${lineCnt} 行${lineCnt > 200 ? "（超出上限 200）" : ""}`
              : `${f.text.length} 字符`;
          }
        }
        if (modelId === "minimax_h3" && ["duration_sec", "frame_length", "fps"].includes(key)) {
          updateDynamicUnits(modelId);
        }
        if ((modelId === "qwen3_asr" || modelId === "qwen3_aligner") && key === "language") {
          renderModelWorkspace(modelId);
          return;
        }
        renderCodeSnippet(modelId);
      };

      el.addEventListener(evt, () => {
        if (dtype === "bool") f[key] = el.checked;
        else if (dtype === "int") {
          const parsed = parseInt(el.value, 10);
          if (!Number.isFinite(parsed)) return;
          f[key] = parsed;
        } else if (dtype === "float") {
          const parsed = parseFloat(el.value);
          if (!Number.isFinite(parsed)) return;
          f[key] = parsed;
        } else if (dtype === "opt-int") {
          if (el.value === "") f[key] = "";
          else {
            const parsed = parseInt(el.value, 10);
            if (!Number.isFinite(parsed)) return;
            f[key] = parsed;
          }
        } else {
          f[key] = el.value;
        }
        syncPeersAndCode();
      });

      if (el.type === "number" && ["int", "float", "opt-int"].includes(dtype)) {
        el.addEventListener("change", () => {
          if (dtype === "opt-int" && el.value.trim() === "") {
            f[key] = "";
            el.value = "";
            syncPeersAndCode();
            return;
          }
          const rawNum = dtype === "float" ? parseFloat(el.value) : parseInt(el.value, 10);
          const fallback = Number.isFinite(Number(f[key])) && f[key] !== "" ? Number(f[key]) : (Number(el.min) || 0);
          const bounded = clampByInputBounds(Number.isFinite(rawNum) ? rawNum : fallback);
          const finalVal = dtype === "float" ? bounded : Math.round(bounded);
          f[key] = finalVal;
          el.value = String(finalVal);
          syncPeersAndCode();
        });
      }
    });

    scope.querySelectorAll("[data-media-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [prefix, mode] = btn.dataset.mediaMode.split(":");
        f[prefix].mode = mode;
        renderModelWorkspace(modelId);
      });
    });
    scope.querySelectorAll("[data-media-file]").forEach((inp) => {
      inp.addEventListener("change", () => {
        setMediaFile(f[inp.dataset.mediaFile], inp.files && inp.files[0] ? inp.files[0] : null);
        renderModelWorkspace(modelId);
      });
    });
    scope.querySelectorAll("[data-media-url]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f[inp.dataset.mediaUrl].url = inp.value;
        refreshCreativeAttachChips(modelId);
        renderCodeSnippet(modelId);
      });
    });
    scope.querySelectorAll("[data-media-b64]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f[inp.dataset.mediaB64].base64 = inp.value;
        refreshCreativeAttachChips(modelId);
        renderCodeSnippet(modelId);
      });
    });

    scope.querySelectorAll("[data-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const act = btn.dataset.action;
        if (act === "reset-preset-size") {
          f.customSize = false;
          const [w, h] = modelId === "minimax_h3"
            ? resolveMiniMaxSize(f.aspect_ratio, f.resolution, false)
            : resolveFlux3Size(f.aspect_ratio, f.resolution, false);
          f.width = w;
          f.height = h;
          renderModelWorkspace(modelId);
        } else if (act === "h3-dur-preset") {
          f.lengthMode = "duration";
          f.duration_sec = parseFloat(btn.dataset.val);
          renderModelWorkspace(modelId);
        } else if (act === "h3-len-mode") {
          f.lengthMode = btn.dataset.val;
          renderModelWorkspace(modelId);
        } else if (act === "flux-add-ref" && f.refs.length < 10) {
          f.refs.push({ mode: "url", url: "", base64: "", file: null, previewUrl: "" });
          renderModelWorkspace(modelId);
        } else if (act === "flux-add-box" && f.layout_boxes.length < 32) {
          f.layout_boxes.push({ id: `obj_${f.layout_boxes.length + 1}`, boxType: "bbox", bboxStr: "200,200,800,800", desc: "" });
          renderModelWorkspace(modelId);
        } else if (act === "mt-mode") {
          f.batchMode = btn.dataset.val === "batch";
          renderModelWorkspace(modelId);
        } else if (act === "mt-swap" && f.source_lang) {
          const prevSrc = f.source_lang;
          f.source_lang = f.target_lang;
          f.target_lang = prevSrc;
          renderModelWorkspace(modelId);
        } else if (act === "mt-clear") {
          if (f.batchMode) f.textsRaw = "";
          else f.text = "";
          renderModelWorkspace(modelId);
        } else if (act === "mt-add-gloss") {
          f.glossary.push({ k: "", v: "" });
          renderModelWorkspace(modelId);
        }
      });
    });

    // Hy-MT3 快捷示例按钮
    scope.querySelectorAll("[data-mt-starter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.mtStarter);
        const [lbl, content] = MODELS.hy_mt3.starters[idx];
        f.batchMode = false;
        f.text = content;
        if (lbl.includes("SRT")) f.format_type = "srt";
        else if (f.format_type === "srt") f.format_type = "plain";
        renderModelWorkspace("hy_mt3");
      });
    });

    const mtCopyTop = $("btnMtCopyTop");
    if (mtCopyTop) {
      mtCopyTop.addEventListener("click", () => {
        const run = appState.runs.hy_mt3;
        if (run && run.status === "succeeded" && run.data) {
          copyText((run.data.translations || []).join("\n"));
        } else {
          toast("暂无译文可复制");
        }
      });
    }

    scope.querySelectorAll("[data-ref-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [idx, mode] = btn.dataset.refMode.split(":");
        f.refs[Number(idx)].mode = mode;
        renderModelWorkspace(modelId);
      });
    });
    scope.querySelectorAll("[data-ref-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = Number(btn.dataset.refDel);
        if (f.refs[idx]) clearMediaAll(f.refs[idx]);
        f.refs.splice(idx, 1);
        renderModelWorkspace(modelId);
      });
    });
    scope.querySelectorAll("[data-ref-file]").forEach((inp) => {
      inp.addEventListener("change", () => {
        setMediaFile(f.refs[Number(inp.dataset.refFile)], inp.files && inp.files[0] ? inp.files[0] : null);
        renderModelWorkspace(modelId);
      });
    });
    scope.querySelectorAll("[data-ref-url]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.refs[Number(inp.dataset.refUrl)].url = inp.value;
        refreshCreativeAttachChips(modelId);
        renderCodeSnippet(modelId);
      });
    });
    scope.querySelectorAll("[data-ref-b64]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.refs[Number(inp.dataset.refB64)].base64 = inp.value;
        refreshCreativeAttachChips(modelId);
        renderCodeSnippet(modelId);
      });
    });
    scope.querySelectorAll("[data-box-id]").forEach((inp) => {
      inp.addEventListener("input", () => { f.layout_boxes[Number(inp.dataset.boxId)].id = inp.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-box-type]").forEach((sel) => {
      sel.addEventListener("change", () => { f.layout_boxes[Number(sel.dataset.boxType)].boxType = sel.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-box-coords]").forEach((inp) => {
      inp.addEventListener("input", () => { f.layout_boxes[Number(inp.dataset.boxCoords)].bboxStr = inp.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-box-desc]").forEach((inp) => {
      inp.addEventListener("input", () => { f.layout_boxes[Number(inp.dataset.boxDesc)].desc = inp.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-box-del]").forEach((btn) => {
      btn.addEventListener("click", () => { f.layout_boxes.splice(Number(btn.dataset.boxDel), 1); renderModelWorkspace(modelId); });
    });

    scope.querySelectorAll("[data-gloss-k]").forEach((inp) => {
      inp.addEventListener("input", () => { f.glossary[Number(inp.dataset.glossK)].k = inp.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-gloss-v]").forEach((inp) => {
      inp.addEventListener("input", () => { f.glossary[Number(inp.dataset.glossV)].v = inp.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-gloss-del]").forEach((btn) => {
      btn.addEventListener("click", () => { f.glossary.splice(Number(btn.dataset.glossDel), 1); renderModelWorkspace(modelId); });
    });
  }

  /* 在右侧输入框粘贴 URL / Base64 时局部刷新底部附件芯片条，不丢失输入焦点 */
  function refreshCreativeAttachChips(modelId) {
    if (MODELS[modelId].workspaceMode !== "creative") return;
    const composer = $("wsComposerRoot");
    if (!composer) return;
    const existing = composer.querySelector(".attach-chips-row");
    const freshHtml = renderComposerAttachChips(modelId);
    if (existing) existing.remove();
    if (freshHtml) {
      composer.insertAdjacentHTML("afterbegin", freshHtml);
      composer.querySelectorAll("[data-clear-media]").forEach((btn) => {
        btn.addEventListener("click", () => {
          clearMediaAll(appState.forms[modelId][btn.dataset.clearMedia]);
          renderModelWorkspace(modelId);
        });
      });
      composer.querySelectorAll("[data-ref-del]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const idx = Number(btn.dataset.refDel);
          const list = appState.forms[modelId].refs;
          if (list[idx]) clearMediaAll(list[idx]);
          list.splice(idx, 1);
          renderModelWorkspace(modelId);
        });
      });
    }
  }

  function updateDynamicUnits(modelId) {
    const f = appState.forms[modelId];
    if (modelId === "minimax_h3") {
      const [rw, rh] = resolveMiniMaxSize(f.aspect_ratio, f.resolution, f.customSize, f.width, f.height);
      const sz = $("h3SizeUnit");
      if (sz) sz.textContent = f.customSize ? `自定义 · ${rw} × ${rh}` : `${rw} × ${rh}`;
      const fpsVal = Number(f.fps || 24);
      const effFrames = f.lengthMode === "frames"
        ? align17k5(f.frame_length)
        : align17k5(Number(f.duration_sec || 5) * fpsVal);
      const effSec = Number((effFrames / fpsVal).toFixed(2));
      const fp = $("h3FramePreview");
      if (fp) fp.textContent = `${effSec}s · ${effFrames} 帧`;
    } else if (modelId === "flux3_klein") {
      const [rw, rh] = resolveFlux3Size(f.aspect_ratio, f.resolution, f.customSize, f.width, f.height);
      const sz = $("fluxSizeUnit");
      if (sz) sz.textContent = f.customSize ? `自定义 · ${rw} × ${rh}` : `${rw} × ${rh}`;
    }
  }

  /* ================= 全能力 API 文档渲染 ================= */
  function renderApiDocs(modelId) {
    const spec = MODELS[modelId];
    $("wsReqTableBody").innerHTML = spec.reqParams
      .map(([k, tier, t, d, c]) => {
        const tierCls = tier === "主要" ? "primary" : "secondary";
        return `<tr>
          <td class="mono">${esc(k)}</td>
          <td><span class="tier-pill ${tierCls}">${esc(tier)}</span></td>
          <td class="mono" style="color:var(--text-muted)">${esc(t)}</td>
          <td class="mono">${esc(d)}</td>
          <td>${esc(c)}</td>
        </tr>`;
      })
      .join("");

    $("wsRespTableBody").innerHTML = spec.respParams
      .map(([k, t, desc]) => `<tr><td class="mono">${esc(k)}</td><td class="mono" style="color:var(--text-muted)">${esc(t)}</td><td>${esc(desc)}</td></tr>`)
      .join("");

    // 模型完整能力与支持枚举区块
    const capBlocks = (spec.capabilities || []).map((cap) => {
      let inner = "";
      if (cap.type === "matrix") {
        inner = `
          <div class="doc-card">
            <div class="table-scroll">
              <table class="data-table">
                <thead><tr>${cap.columns.map((col) => `<th>${esc(col)}</th>`).join("")}</tr></thead>
                <tbody>${cap.rows.map((row) => `<tr>${row.map((cell, i) => `<td class="${i < 2 ? "mono" : ""}">${esc(cell)}</td>`).join("")}</tr>`).join("")}</tbody>
              </table>
            </div>
          </div>
        `;
      } else if (cap.type === "tags") {
        inner = `<div class="enum-tags">${cap.items.map((it) => `<span class="enum-tag">${esc(it)}</span>`).join("")}</div>`;
      } else if (cap.type === "notes") {
        inner = `<ul class="cap-notes">${cap.items.map((it) => `<li>${esc(it)}</li>`).join("")}</ul>`;
      }
      return `<div class="cap-block"><div class="cap-block-title">${esc(cap.title)}</div>${inner}</div>`;
    });
    $("wsCapRoot").innerHTML = capBlocks.join("");
    $("wsSampleResp").textContent = JSON.stringify(spec.sampleResponse || {}, null, 2);

    renderCodeSnippet(modelId);
  }

  function renderCodeSnippet(modelId) {
    if (!MODELS[modelId]) return;
    const { payload, files, isAsync } = buildRequestBundle(modelId, true);
    $("wsCodeSnippet").textContent = generateSnippet({
      modelId,
      origin: appState.origin,
      apiKey: '',
      lang: appState.codeLang,
      payload,
      files,
      isAsync,
    });
  }

  /* ================= 运行与异步轮询 ================= */
  function isRunActive(run) {
    return ["submitting", "queued", "running"].includes(run?.status);
  }

  function syncRunButtonState(modelId) {
    if (appState.route !== modelId) return;
    const btn = $("btnRunModel");
    if (btn) btn.disabled = isRunActive(appState.runs[modelId]);
  }

  function clearRunTimers(run) {
    if (!run) return;
    if (run.timerId) clearInterval(run.timerId);
    if (run.pollId) clearInterval(run.pollId);
    run.timerId = null;
    run.pollId = null;
  }

  function prepareRunRequest(modelId) {
    const spec = MODELS[modelId];
    const { payload, files } = buildRequestBundle(modelId, false);

    if ((modelId === "minimax_h3" || modelId === "flux3_klein") && !payload.prompt) {
      toast("请先输入提示词描述", "err");
      return;
    }
    if (modelId === "flux3_klein") {
      const boxes = appState.forms.flux3_klein.layout_boxes;
      for (let i = 0; i < boxes.length; i += 1) {
        const b = boxes[i];
        if (!b.id.trim() && !b.bboxStr.trim()) continue;
        if (!b.id.trim()) { toast(`第 ${i + 1} 个布局框缺少区域 ID`, "err"); return; }
        if (!parseLayoutBoxCoords(b.bboxStr)) {
          toast(`第 ${i + 1} 个布局框坐标须为 4 个 0~1000 整数且满足 y1≤y2, x1≤x2`, "err");
          return;
        }
      }
    }
    if (["qwen3_asr", "qwen3_aligner", "bs_roformer"].includes(modelId)) {
      const media = appState.forms[modelId].audio;
      if (media.mode === "file" && !media.file) { toast("请先选择音视频文件", "err"); return; }
      if (media.mode === "url" && !media.url.trim()) { toast("请输入公网直链 URL", "err"); return; }
      if (media.mode === "base64" && !media.base64.trim()) { toast("请输入 Base64 数据", "err"); return; }
    }
    if (modelId === "qwen3_aligner") {
      const txt = appState.forms.qwen3_aligner.text;
      if (!txt.trim()) { toast("请输入待对齐原文", "err"); return; }
      if (txt.length > 20000) { toast("待对齐原文不能超过 20000 字符", "err"); return; }
    }
    if (modelId === "hy_mt3") {
      const f = appState.forms.hy_mt3;
      if (!f.batchMode && !f.text.trim()) { toast("请输入待翻译原文", "err"); return; }
      if (f.batchMode && !f.textsRaw.trim()) { toast("请输入批量原文", "err"); return; }
      if (f.batchMode && f.textsRaw.split("\n").length > 200) {
        toast("批量翻译最多支持 200 条文本，请分批提交", "err");
        return;
      }
    }

    // 方案 A（纯手动守门）：推理前强制检查模型已手动加载到 GPU 显存，绝不做隐式加载或自动卸载
    const meta = appState.modelsMeta[modelId];
    if (!meta || !appState.modelsObservedAt || !meta.local_disk_ready || (meta.evidence && meta.evidence.evidence_status !== "verified")) {
      toast(!meta?.local_disk_ready ? "请先拉取并校验本地 SSD 权重" : "模型位置待确认，请刷新节点状态", "err");
      return;
    }
    if (modelId==="qwen3_asr" && (payload.with_timestamps || ["srt","vtt"].includes(payload.response_format)) && !appState.modelsMeta.qwen3_aligner?.in_vram) {
      toast("时间戳及字幕需要先手动将 Aligner 加载至显存","err"); return;
    }
    if (!meta.in_vram && !meta.resident) {
      const localOk = meta.local_disk_ready === true;
      if (meta.in_ram) {
        toast(`${spec.shortName} 当前在系统内存中，请先点击右上角「加载显存」后再执行`, "err");
      } else if (!localOk) {
        toast(`${spec.shortName} 尚未拉取到本地磁盘，请先依次操作：① 拉取到磁盘 → ② 入驻内存 → ③ 加载显存`, "err");
      } else {
        toast(`${spec.shortName} 尚未入驻内存与显存，请先点击「入驻内存」，再点击「加载显存」`, "err");
      }
      return;
    }

    return { payload, files: files.filter((f) => !f.placeholder && f.file) };
  }

  async function runCurrentModel() {
    const modelId = appState.route;
    const spec = MODELS[modelId];
    if (!spec || isRunActive(appState.runs[modelId])) return;
    const runObj = {
      status: "submitting",
      startedAt: Date.now(),
      taskId: null,
      stageInfo: computeLiveStageInfo(null),
      data: null,
      rawText: null,
      rawFormat: null,
      error: null,
      timerId: null,
      pollId: null,
    };
    try {
      const request = prepareRunRequest(modelId);
      if (!request) return;
      const { payload, files } = request;
      appState.runs[modelId] = runObj;
      setOutputTab("result");
      syncRunButtonState(modelId);
      renderResultPanel(modelId);
      runObj.timerId = setInterval(() => {
        if (appState.route !== modelId) return;
        const el = $("wsResultRoot").querySelector(".timer-mono");
        if (el) el.textContent = fmtDuration((Date.now() - runObj.startedAt) / 1000);
      }, 500);

      let fetchOpts;
      if (files.length) {
        const fd = new FormData();
        files.forEach((f) => fd.append(f.field, f.file, f.filename));
        Object.entries(payload).forEach(([k, v]) => {
          if (v === undefined || v === null || v === "") return;
          fd.append(k, typeof v === "object" ? JSON.stringify(v) : String(v));
        });
        fetchOpts = { method: "POST", headers: authHeaders(), body: fd };
      } else {
        fetchOpts = {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify(payload),
        };
      }

      const identity = JSON.stringify([payload, files.map(f => [f.field, f.filename])]);
      let submission = appState.pendingSubmissions[modelId];
      if (!submission || submission.identity !== identity || files.some((f, i) => f.file !== submission.files[i])) {
        submission = {
          identity,
          files: files.map(f => f.file),
          key: globalThis.crypto?.randomUUID?.() || (Date.now() + "-" + Math.random()),
        };
        appState.pendingSubmissions[modelId] = submission;
      }
      fetchOpts.headers["Idempotency-Key"] = submission.key;
      const resp = await fetch(`${appState.origin}${spec.endpoint}`, fetchOpts);
      if (!resp.ok) {
        if (resp.status >= 400 && resp.status < 500 && resp.status !== 408) delete appState.pendingSubmissions[modelId];
        throw new Error(await parseErrorResponse(resp));
      }

      const ctype = (resp.headers.get("content-type") || "").toLowerCase();
      if (resp.status === 202) {
        const task = await resp.json();
        if (!task.task_id) throw new Error("服务端返回的任务缺少任务 ID");
        delete appState.pendingSubmissions[modelId];
        updateRunFromTask(modelId, runObj, task);
        return;
      }

      if (ctype.includes("application/json")) runObj.data = await resp.json();
      else { runObj.rawText = await resp.text(); runObj.rawFormat = payload.response_format || "text"; }
      delete appState.pendingSubmissions[modelId];
      clearRunTimers(runObj);
      runObj.status = "succeeded";
      syncRunButtonState(modelId);
      if (appState.route === modelId) renderResultPanel(modelId);
      refreshAllStatus();
      toast(`${spec.shortName} 执行完成`, "ok");
    } catch (err) {
      if (runObj.taskId) {
        toast(`任务 ${runObj.taskId} 已受理，显示失败：${err.message}`, "err");
        return;
      }
      clearRunTimers(runObj);
      runObj.status = "failed";
      runObj.error = err.message;
      appState.runs[modelId] = runObj;
      syncRunButtonState(modelId);
      if (appState.route === modelId) renderResultPanel(modelId);
      toast("执行失败", "err");
    }
  }

  function computeLiveStageInfo(task) {
    if (!task) return { text: "正在提交请求，等待服务端响应...", pct: null };
    if (task.phase === "cancelling") return { text:"正在停止，等待引擎确认", pct:null };
    if (task.status === "running" && task.progress?.stage) {
      const age = Math.floor((Number(task.heartbeat_at) - Number(task.progress.observed_at)) || 0);
      const suffix = task.progress.observed_at && age >= 5 ? " · 距上次引擎进度 " + age + " 秒" : "";
      return { text: task.progress.stage + suffix, pct: task.progress.progress_pct ?? null };
    }
    if (Array.isArray(task.timeline) && task.timeline.length) {
      const last = task.timeline[task.timeline.length - 1];
      return {
        text: `[${last.stage}] ${last.message}`,
        pct: null,
      };
    }
    return {
      text: task.status === "queued" ? "任务已入队，等待执行" : "任务正在执行，等待进度更新",
      pct: null,
    };
  }

  function renderLiveRunProgressHtml(stageText, pct) {
    const hasPct = pct !== null && pct !== undefined && Number.isFinite(Number(pct));
    const clamped = hasPct ? Math.min(100, Math.max(0, Number(pct))) : 45;
    return `
      <div class="stage-progress-box" style="width:100%;max-width:440px">
        <div class="stage-progress-head">
          <span class="stage-progress-label" data-live-stage>${esc(stageText)}</span>
          <span class="stage-progress-meta" data-live-pct>${hasPct ? `${Math.round(clamped)}%` : ""}</span>
        </div>
        <div class="stage-progress-track">
          <div class="stage-progress-fill${hasPct ? "" : " indeterminate"}" data-live-fill style="width:${clamped}%"></div>
        </div>
      </div>
    `;
  }

  function applyLiveStageToDom(root, info) {
    if (!root) return;
    const stageEl = root.querySelector("[data-live-stage]");
    if (stageEl) stageEl.textContent = info.text;
    const pctEl = root.querySelector("[data-live-pct]");
    const fillEl = root.querySelector("[data-live-fill]");
    if (info.pct !== null && info.pct !== undefined && Number.isFinite(Number(info.pct))) {
      const clamped = Math.min(100, Math.max(0, Number(info.pct)));
      if (pctEl) pctEl.textContent = `${Math.round(clamped)}%`;
      if (fillEl) {
        fillEl.classList.remove("indeterminate");
        fillEl.style.width = `${clamped}%`;
      }
    } else {
      if (pctEl) pctEl.textContent = "";
      if (fillEl) {
        fillEl.classList.add("indeterminate");
        fillEl.style.width = "45%";
      }
    }
  }

  function updateRunFromTask(modelId, runObj, task) {
    if ((task.seq ?? 0)<(runObj.seq ?? 0) || (runObj.terminal && ["queued","running"].includes(task.status))) return;
    const existing=appState.runsById.get(task.task_id);
    if (existing && existing!==runObj) clearRunTimers(existing);
    runObj.seq=task.seq ?? 0;
    runObj.model=modelId;
    runObj.phase=task.phase;
    appState.runsById.set(task.task_id,runObj);
    const firstReceipt = !runObj.taskId;
    runObj.taskId = task.task_id;
    runObj.status = task.status || "queued";
    if (isRunActive(runObj)) {
      runObj.stageInfo = computeLiveStageInfo(task);
      if (firstReceipt) {
        startTaskPolling(modelId, runObj);
        refreshAllStatus();
      }
      if (appState.route !== modelId || appState.runs[modelId]!==runObj) return;
      if (firstReceipt || !$("btnCancelLiveTask")) {
        renderResultPanel(modelId);
      } else {
        const root = $("wsResultRoot");
        const badge = root.querySelector("[data-live-status]");
        if (badge) badge.textContent = statusMeta(runObj.status).label;
        applyLiveStageToDom(root, runObj.stageInfo);
      }
      return;
    }

    runObj.terminal=true;
    if (appState.runs[modelId]===runObj) {
      const remaining=[...appState.runsById.values()].find(r=>r!==runObj && r.model===modelId && isRunActive(r));
      if (remaining) appState.runs[modelId]=remaining;
    }
    clearRunTimers(runObj);
    if (task.status === "succeeded") {
      runObj.data = task.result;
      toast(`${MODELS[modelId].shortName} 执行完成`, "ok");
    } else if (task.status === "cancelled") {
      toast(`${MODELS[modelId].shortName} 任务已停止`);
    } else {
      runObj.error = task.error
        ? `[${task.error.code}] ${task.error.message}${task.error.details ? `\n${JSON.stringify(task.error.details, null, 2)}` : ""}`
        : "任务失败";
    }
    syncRunButtonState(modelId);
    if (appState.route === modelId) renderResultPanel(modelId);
    refreshAllStatus();
  }

  const taskReads=new Map();
  function readTask(taskId) {
    if (!taskReads.has(taskId)) {
      const url=appState.origin+"/api/v1/tasks/"+encodeURIComponent(taskId);
      const promise=fetch(url,{headers:authHeaders(),signal:AbortSignal.timeout(10000)}).then(async res=>{
        if (!res.ok) throw new Error(await parseErrorResponse(res));
        return res.json();
      }).finally(()=>taskReads.delete(taskId));
      taskReads.set(taskId,promise);
    }
    return taskReads.get(taskId);
  }

  function startTaskPolling(modelId, runObj) {
    const taskId = runObj.taskId;
    let inFlight = false;
    runObj.pollId = setInterval(async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const task=await readTask(taskId);
        if (!isRunActive(runObj)) return;
        if (task.task_id !== taskId) throw new Error("服务端返回的任务 ID 不匹配");
        updateRunFromTask(modelId, runObj, task);
      } catch (err) {
        if (!isRunActive(runObj)) return;
        runObj.stageInfo = { text: `任务状态查询失败，正在重试：${err.message}`, pct: null };
        if (appState.route === modelId && appState.runs[modelId]===runObj) applyLiveStageToDom($("wsResultRoot"), runObj.stageInfo);
      } finally {
        inFlight = false;
      }
    }, 2000);
  }

  /* ================= 主舞台结果渲染（按三种模式精准局部更新） ================= */
  function updateTaskSelector(modelId) {
    const box=$("workspaceTaskChoice");
    const runs=Array.from(appState.runsById.values()).filter(r=>r.model===modelId && isRunActive(r));
    box.hidden=runs.length<2;
    if (!box.hidden) {
      const select=box.querySelector("select");
      select.replaceChildren(...runs.map(r=>new Option(statusMeta(r.status).label+" · "+r.taskId.slice(0,10),r.taskId)));
      select.value=appState.runs[modelId]?.taskId || "";
      select.onchange=()=>{appState.runs[modelId]=appState.runsById.get(select.value); renderResultPanel(modelId);};
    }
  }

  let restoring=false;
  async function restoreActiveTasks() {
    if (restoring) return;
    restoring=true;
    try {
      const res = await fetch(appState.origin + "/api/v1/tasks?active=true", {
        headers: authHeaders(), signal: AbortSignal.timeout(10000)
      });
      if (!res.ok) throw new Error(await parseErrorResponse(res));
      const {tasks = []} = await res.json();
      tasks.sort((a,b)=>(a.status==="running"?0:1)-(b.status==="running"?0:1) || a.created_at-b.created_at);
      for (const t of tasks) {
        if (!MODELS[t.model]) continue;
        let run=appState.runsById.get(t.task_id);
        if (!run) {
          run={model:t.model,taskId:t.task_id,startedAt:t.created_at*1000,seq:t.seq || 0,status:t.status};
          appState.runsById.set(t.task_id,run);
          if (!isRunActive(appState.runs[t.model])) appState.runs[t.model]=run;
          startTaskPolling(t.model,run);
        }
        updateRunFromTask(t.model,run,t);
      }
      if (MODELS[appState.route]) { updateTaskSelector(appState.route); syncRunButtonState(appState.route); }
    } catch (err) {
      $("workspaceTaskStatus").textContent="活动任务同步失败 · "+err.message;
      return;
    } finally { restoring=false; }
    $("workspaceTaskStatus").textContent="";
  }

  function renderResultPanel(modelId) {
    updateTaskSelector(modelId);
    const spec = MODELS[modelId];
    const run = appState.runs[modelId];

    // 1. 翻译双栏模式：仅更新右侧译文面板
    if (spec.workspaceMode === "translate") {
      const body = $("mtOutputBody");
      const metaHead = $("mtOutputHeadMeta");
      if (!body || !metaHead) return;

      if (!run) {
        metaHead.innerHTML = `<span class="field-label">译文</span>`;
        body.innerHTML = `<div class="translate-output-empty"><img class="vendor-logo lg" src="${esc(spec.logo)}" alt="" style="opacity:0.75" /><div>在左侧输入待译内容并点击“开始翻译”</div></div>`;
        return;
      }

      if (isRunActive(run)) {
        const stLabel = run.status === "submitting" ? "提交中" : statusMeta(run.status).label;
        const info = run.stageInfo;
        metaHead.innerHTML = `<span class="field-label">译文</span><span class="badge warn" data-live-status>${esc(stLabel)}</span>`;
        body.innerHTML = `
          <div class="translate-output-empty">
            <div class="timer-mono">${fmtDuration((Date.now() - run.startedAt) / 1000)}</div>
            ${renderLiveRunProgressHtml(info.text, info.pct)}
            <div class="row-inline">
              ${run.taskId ? `<button type="button" class="btn sm danger-soft" id="btnCancelLiveTask">停止任务</button>` : ""}
              ${run.taskId ? `<button type="button" class="btn sm tonal" id="btnOpenLiveTaskDetail">查看过程详情 (${esc(run.taskId)})</button>` : ""}
            </div>
          </div>
        `;
        if ($("btnOpenLiveTaskDetail") && run.taskId) {
          $("btnOpenLiveTaskDetail").addEventListener("click", () => openTaskDetailModal(run.taskId));
        }
        if ($("btnCancelLiveTask") && run.taskId) {
          $("btnCancelLiveTask").addEventListener("click", () => cancelTask(run.taskId));
        }
        return;
      }

      if (run.status === "cancelled") {
        metaHead.innerHTML = `<span class="field-label">译文</span><span class="badge cancelled">已取消</span>`;
        body.innerHTML = `
          <div class="translate-output-empty">
            <div style="font-size:14px;color:var(--text-secondary)">本次翻译任务已手动停止</div>
            ${run.taskId ? `<button type="button" class="btn sm tonal" id="btnOpenCancelledTaskDetail">查看任务记录 (${esc(run.taskId)})</button>` : ""}
          </div>
        `;
        if ($("btnOpenCancelledTaskDetail") && run.taskId) {
          $("btnOpenCancelledTaskDetail").addEventListener("click", () => openTaskDetailModal(run.taskId));
        }
        return;
      }

      if (run.status === "failed") {
        metaHead.innerHTML = `<span class="field-label">译文</span><span class="badge err">翻译失败</span>`;
        body.innerHTML = `<div class="err-banner">${esc(run.error)}</div>`;
        return;
      }

      const d = run.data || {};
      const list = d.translations || [];
      metaHead.innerHTML = `
        <span class="field-label">译文</span>
        <span class="badge ok">已完成</span>
        <span class="meta-chip">${esc(d.target_lang || "")}</span>
        <span class="meta-chip">${d.count || list.length} 条 · ${d.elapsed_sec ?? "--"}s</span>
      `;
      if (list.length <= 1) {
        body.innerHTML = `<div>${esc(d.translated_text ?? list[0] ?? "")}</div>`;
      } else {
        body.innerHTML = `
          <div class="doc-card">
            <div class="table-scroll">
              <table class="data-table">
                <thead><tr><th style="width:48px">#</th><th>译文</th></tr></thead>
                <tbody>${list.map((t, i) => `<tr><td class="mono">${i + 1}</td><td>${esc(t)}</td></tr>`).join("")}</tbody>
              </table>
            </div>
          </div>
        `;
      }
      return;
    }

    // 2. 音视频流式模式：仅更新下方 #audioOutputRoot；3. 视觉创作模式：更新 #wsResultRoot
    const root = spec.workspaceMode === "audio" ? $("audioOutputRoot") : $("wsResultRoot");
    if (!root) return;

    if (!run) {
      if (spec.workspaceMode === "audio") {
        root.innerHTML = `
          <div class="flow-hint-card">
            <img class="vendor-logo lg" src="${esc(spec.logo)}" alt="${esc(spec.shortName)}" />
            <div style="font-size:15px;font-weight:500;color:var(--text-primary)">准备就绪</div>
            <div class="empty-desc">${esc(spec.emptyHint)}</div>
          </div>
        `;
        return;
      }

      const starters = (spec.starters || []).length
        ? `<div class="starter-grid">${spec.starters
            .map(([lbl], idx) => `<button type="button" class="starter-chip" data-starter-idx="${idx}">${esc(lbl)}</button>`)
            .join("")}</div>`
        : "";
      root.innerHTML = `
        <div class="empty-stage">
          <div class="empty-logo-ring">
            <img class="vendor-logo xl" src="${esc(spec.logo)}" alt="${esc(spec.shortName)}" />
          </div>
          <div class="empty-title">${esc(spec.shortName)}</div>
          <div class="empty-desc">${esc(spec.emptyHint)}</div>
          ${starters}
        </div>
      `;
      root.querySelectorAll("[data-starter-idx]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const idx = Number(btn.dataset.starterIdx);
          appState.forms[modelId].prompt = spec.starters[idx][1];
          renderModelWorkspace(modelId);
        });
      });
      return;
    }

    if (isRunActive(run)) {
      const stLabel = run.status === "submitting" ? "提交中" : statusMeta(run.status).label;
      const info = run.stageInfo;
      root.innerHTML = `
        <div class="empty-stage" style="min-height:240px">
          <div class="empty-logo-ring">
            <img class="vendor-logo xl" src="${esc(spec.logo)}" alt="" />
          </div>
          <div class="timer-mono">${fmtDuration((Date.now() - run.startedAt) / 1000)}</div>
          ${renderLiveRunProgressHtml(info.text, info.pct)}
          <div class="row-inline">
            <span class="badge warn" data-live-status>${esc(stLabel)}</span>
            ${run.taskId ? `<button type="button" class="btn sm danger-soft" id="btnCancelLiveTask">停止任务</button>` : ""}
            ${run.taskId ? `<button type="button" class="btn sm tonal" id="btnOpenLiveTaskDetail">查看过程详情 (${esc(run.taskId)})</button>` : ""}
          </div>
        </div>
      `;
      if ($("btnOpenLiveTaskDetail") && run.taskId) {
        $("btnOpenLiveTaskDetail").addEventListener("click", () => openTaskDetailModal(run.taskId));
      }
      if ($("btnCancelLiveTask") && run.taskId) {
        $("btnCancelLiveTask").addEventListener("click", () => cancelTask(run.taskId));
      }
      return;
    }

    if (run.status === "cancelled") {
      root.innerHTML = `
        <div class="result-surface">
          <div class="result-bar">
            <span class="badge cancelled">任务已取消</span>
            ${run.taskId ? `<button type="button" class="btn sm tonal" id="btnOpenCancelledTaskDetail">查看任务记录 (${esc(run.taskId)})</button>` : ""}
          </div>
          <div class="empty-desc" style="padding:12px 4px">该任务已由你手动停止，模型显存与内存保持不变，可随时重新发起。</div>
        </div>
      `;
      if ($("btnOpenCancelledTaskDetail") && run.taskId) {
        $("btnOpenCancelledTaskDetail").addEventListener("click", () => openTaskDetailModal(run.taskId));
      }
      return;
    }

    if (run.status === "failed") {
      root.innerHTML = `
        <div class="result-surface">
          <div class="result-bar">
            <span class="badge err">执行失败</span>
            ${run.taskId ? `<button type="button" class="btn sm tonal" id="btnOpenErrTaskDetail">查看错误与过程详情 (${esc(run.taskId)})</button>` : ""}
          </div>
          <div class="err-banner">${esc(run.error)}</div>
        </div>
      `;
      if ($("btnOpenErrTaskDetail") && run.taskId) {
        $("btnOpenErrTaskDetail").addEventListener("click", () => openTaskDetailModal(run.taskId));
      }
      return;
    }

    if (run.rawText !== null && run.rawText !== undefined) {
      const ext = run.rawFormat || "txt";
      root.innerHTML = `
        <div class="result-surface">
          <div class="result-bar">
            <div class="row-inline">
              <span class="badge ok">已完成</span>
              <span class="meta-chip">${esc(ext.toUpperCase())}</span>
            </div>
            <div class="row-inline">
              <button type="button" class="btn sm" id="btnCopyRaw">复制</button>
              <button type="button" class="btn sm primary" id="btnDlRaw">下载 .${esc(ext)}</button>
            </div>
          </div>
          <pre class="text-result-box mono">${esc(run.rawText)}</pre>
        </div>
      `;
      $("btnCopyRaw").addEventListener("click", () => copyText(run.rawText));
      $("btnDlRaw").addEventListener("click", () => downloadTextFile(`${modelId}.${ext}`, run.rawText));
      return;
    }

    const d = run.data || {};
    let html = "";
    if (modelId === "minimax_h3") {
      html = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="badge ok">已完成</span>
            <span class="meta-chip">${d.width}×${d.height}</span>
            <span class="meta-chip">${d.frame_length}f · ${d.fps}fps</span>
            <span class="meta-chip">seed ${d.seed}</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
          <a class="btn sm primary" href="${esc(d.url)}" target="_blank" rel="noopener" download="${esc(d.filename)}">下载 ${esc((d.output_format || "mp4").toUpperCase())}</a>
        </div>
        <video class="preview-video" controls autoplay playsinline src="${esc(d.url)}"></video>
      `;
    } else if (modelId === "flux3_klein") {
      const imgs = d.images || [];
      html = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="badge ok">已完成</span>
            <span class="meta-chip">${imgs.length} 张</span>
            <span class="meta-chip">${d.num_inference_steps} steps</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
        </div>
        <div class="image-grid">
          ${imgs.map((im) => `
            <div class="image-tile">
              <img src="${esc(im.url)}" alt="${esc(im.filename)}" />
              <div class="image-tile-bar">
                <span class="mono">${im.width}×${im.height} · ${im.seed}</span>
                <div class="row-inline">
                  <button type="button" class="btn sm tonal" data-pipe-h3="${esc(im.url)}">送 H3 首帧</button>
                  <a class="btn sm primary" href="${esc(im.url)}" target="_blank" rel="noopener" download="${esc(im.filename)}">下载</a>
                </div>
              </div>
            </div>
          `).join("")}
        </div>
      `;
    } else if (modelId === "qwen3_asr") {
      const ts = d.timestamps || [];
      html = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="badge ok">已完成</span>
            <span class="meta-chip">${esc(d.language || d.requested_language || "auto")}</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
          <div class="row-inline">
            <button type="button" class="btn sm tonal" id="btnAsrToMt">送 Hy-MT3 翻译</button>
            <button type="button" class="btn sm tonal" id="btnAsrToAlign">送 Aligner</button>
            ${d.srt ? `<button type="button" class="btn sm" id="btnDlSrt">导出 SRT</button>` : ""}
            ${d.vtt ? `<button type="button" class="btn sm" id="btnDlVtt">导出 VTT</button>` : ""}
            <button type="button" class="btn sm primary" id="btnCopyAsr">复制文本</button>
          </div>
        </div>
        <div class="text-result-box">${esc(d.text || "")}</div>
        ${ts.length ? `<div class="ts-chips">${ts.map((t) => `<span class="ts-chip"><span>${esc(t.text)}</span><span class="ts-time">${Number(t.start_time).toFixed(2)}s</span></span>`).join("")}</div>` : ""}
      `;
    } else if (modelId === "qwen3_aligner") {
      const items = d.alignments || [];
      html = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="badge ok">已完成</span>
            <span class="meta-chip">${esc(d.language)}</span>
            <span class="meta-chip">${esc(d.granularity)}</span>
            <span class="meta-chip">${items.length} units</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
          <div class="row-inline">
            <button type="button" class="btn sm" id="btnAlSrt">导出 SRT</button>
            <button type="button" class="btn sm" id="btnAlVtt">导出 VTT</button>
            <button type="button" class="btn sm primary" id="btnAlJson">导出 JSON</button>
          </div>
        </div>
        <div class="ts-chips">${items.map((t) => `<span class="ts-chip"><span>${esc(t.text)}</span><span class="ts-time">${Number(t.start_time).toFixed(2)}–${Number(t.end_time).toFixed(2)}s</span></span>`).join("")}</div>
      `;
    } else if (modelId === "bs_roformer") {
      const stems = d.stems || [];
      html = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="badge ok">已完成</span>
            <span class="meta-chip">${esc((d.output_format || "").toUpperCase())}</span>
            <span class="meta-chip">${d.sample_rate} Hz</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
        </div>
        ${stems.map((s) => `
          <div class="stem-card">
            <div class="field-head">
              <span class="field-label">${esc(s.stem)}</span>
              <a class="btn sm primary" href="${esc(s.url)}" target="_blank" rel="noopener" download="${esc(s.filename)}">下载音轨</a>
            </div>
            <audio controls src="${esc(s.url)}"></audio>
          </div>
        `).join("")}
      `;
    }

    const taskDetailChip = run.taskId
      ? `<div style="display:flex;justify-content:flex-end"><button type="button" class="btn sm tonal" id="btnOpenCurrentTaskDetail">查看任务执行详情 (${esc(run.taskId)})</button></div>`
      : "";
    root.innerHTML = `<div class="result-surface">${html}${taskDetailChip}${renderMarkdownJsonBox("完整响应 JSON", d, { collapsible: true, collapsed: true })}</div>`;
    bindMarkdownCodeBlocks(root);
    if ($("btnOpenCurrentTaskDetail") && run.taskId) {
      $("btnOpenCurrentTaskDetail").addEventListener("click", () => openTaskDetailModal(run.taskId));
    }

    root.querySelectorAll("[data-pipe-h3]").forEach((btn) => {
      btn.addEventListener("click", () => {
        appState.forms.minimax_h3.first_frame = { mode: "url", url: btn.dataset.pipeH3, base64: "", file: null, previewUrl: "" };
        navigate("minimax_h3", true);
        toast("已填入 MiniMax-H3 首帧", "ok");
      });
    });
    if ($("btnCopyAsr")) $("btnCopyAsr").addEventListener("click", () => copyText(d.text || ""));
    if ($("btnAsrToMt")) $("btnAsrToMt").addEventListener("click", () => { appState.forms.hy_mt3.batchMode = false; appState.forms.hy_mt3.text = d.text || ""; navigate("hy_mt3", true); });
    if ($("btnAsrToAlign")) $("btnAsrToAlign").addEventListener("click", () => { appState.forms.qwen3_aligner.text = d.text || ""; navigate("qwen3_aligner", true); });
    if ($("btnDlSrt")) $("btnDlSrt").addEventListener("click", () => downloadTextFile("qwen3_asr.srt", d.srt));
    if ($("btnDlVtt")) $("btnDlVtt").addEventListener("click", () => downloadTextFile("qwen3_asr.vtt", d.vtt));
    if ($("btnAlSrt")) $("btnAlSrt").addEventListener("click", () => downloadTextFile("alignment.srt", d.srt || ""));
    if ($("btnAlVtt")) $("btnAlVtt").addEventListener("click", () => downloadTextFile("alignment.vtt", d.vtt || ""));
    if ($("btnAlJson")) $("btnAlJson").addEventListener("click", () => downloadTextFile("alignment.json", JSON.stringify(d, null, 2)));
  }

  /* ================= 任务队列与高质感任务详情弹窗 ================= */
  function syncTaskListAutoRefresh() {
    const hasActive = appState.tasksList.some((t) => t.status === "queued" || t.status === "running");
    if (appState.route === "tasks" && hasActive) {
      if (!appState.taskListPollTimer) {
        appState.taskListPollTimer = setInterval(() => {
          if (document.hidden || appState.route !== "tasks") {
            clearInterval(appState.taskListPollTimer);
            appState.taskListPollTimer = null;
            return;
          }
          refreshTasks();
          refreshAllStatus(false, false);
        }, 3000);
      }
    } else if (appState.taskListPollTimer) {
      clearInterval(appState.taskListPollTimer);
      appState.taskListPollTimer = null;
    }
  }

  async function refreshTasks() {
    try {
      const qs = new URLSearchParams({ limit: "100" });
      if (appState.taskFilter) qs.set("status", appState.taskFilter);
      const r = await fetch(`${appState.origin}/api/v1/tasks?${qs.toString()}`, { headers: authHeaders() });
      if (!r.ok) throw new Error(await parseErrorResponse(r));
      const data = await r.json();
      appState.tasksList = data.tasks || [];
      renderTasksTable();
      syncTaskListAutoRefresh();
    } catch (err) {
      $("tasksTableBody").innerHTML = `<tr><td colspan="7">${esc(err.message)}</td></tr>`;
    }
  }

  async function cancelTask(taskId) {
    if (!taskId) return;
    try {
      const r = await fetch(`${appState.origin}/api/v1/tasks/${encodeURIComponent(taskId)}/cancel`, {
        method: "POST",
        headers: authHeaders(),
      });
      if (!r.ok) throw new Error(await parseErrorResponse(r));
      const updated = await r.json();
      const current=appState.runsById.get(taskId);
      if (current) updateRunFromTask(updated.model || current.model,current,updated);
      const idx = appState.tasksList.findIndex((x) => x.task_id === taskId);
      if (idx >= 0) appState.tasksList[idx] = updated;
      if (appState.modalTaskId === taskId) {
        appState.modalTaskData = updated;
        renderTaskDetailModal(updated);
      }
      Object.entries(appState.runs).forEach(([mid, runObj]) => {
        if (runObj && runObj.taskId === taskId && updated.status === "cancelled") {
          clearRunTimers(runObj);
          runObj.status = "cancelled";
          syncRunButtonState(mid);
          if (appState.route === mid) renderResultPanel(mid);
        }
      });
      toast(updated.status === "cancelled" ? "任务已停止" : "已发送停止信号，正在安全中断当前步骤...", "ok");
      if (appState.route === "tasks") refreshTasks();
      refreshAllStatus(false, false);
    } catch (err) {
      toast(`停止任务失败：${err.message}`, "err");
    }
  }

  function renderTasksTable() {
    const tbody = $("tasksTableBody");
    if (!appState.tasksList.length) {
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:42px">暂无任务记录</td></tr>`;
      return;
    }

    tbody.innerHTML = appState.tasksList.map((t) => {
      const st = statusMeta(t.status);
      const spec = MODELS[t.model];
      const modeTag = t.mode === "sync"
        ? `<span class="task-mode-tag sync">同步</span>`
        : `<span class="task-mode-tag">异步</span>`;
      const modelCell = spec
        ? `<div class="row-inline"><img class="vendor-logo" style="width:18px;height:18px" src="${esc(spec.logo)}" alt="" /><span>${esc(spec.shortName)}</span>${modeTag}</div>`
        : `<div class="row-inline"><span>${esc(t.model)}</span>${modeTag}</div>`;
      const summary = Object.entries(t.params_summary || {}).slice(0, 3).map(([k, v]) => `${k}=${v}`).join(" · ");
      const canCancel = t.status === "queued" || t.status === "running";
      const canDel = t.status === "succeeded" || t.status === "failed" || t.status === "cancelled";
      return `
        <tr>
          <td><button type="button" class="task-id-link" data-open-detail="${esc(t.task_id)}" title="点击查看任务详情">${esc(t.task_id)}</button></td>
          <td>${modelCell}</td>
          <td><span class="badge ${st.cls}">${esc(st.label)}</span></td>
          <td style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--text-secondary)" title="${esc(summary)}">${esc(summary || "--")}</td>
          <td class="tabular">${t.elapsed_sec != null ? `${t.elapsed_sec}s` : "--"}</td>
          <td class="tabular">${fmtTime(t.created_at)}</td>
          <td>
            <div class="row-inline">
              <button type="button" class="btn sm tonal" data-open-detail="${esc(t.task_id)}">详情</button>
              ${canCancel ? `<button type="button" class="btn sm danger-soft" data-cancel-task="${esc(t.task_id)}">停止</button>` : ""}
              ${canDel ? `<button type="button" class="btn sm danger-ghost" data-del-task="${esc(t.task_id)}">删除</button>` : ""}
            </div>
          </td>
        </tr>
      `;
    }).join("");

    tbody.querySelectorAll("[data-open-detail]").forEach((btn) => {
      btn.addEventListener("click", () => openTaskDetailModal(btn.dataset.openDetail));
    });

    tbody.querySelectorAll("[data-cancel-task]").forEach((btn) => {
      btn.addEventListener("click", () => cancelTask(btn.dataset.cancelTask));
    });

    tbody.querySelectorAll("[data-del-task]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const tid = btn.dataset.delTask;
        try {
          const r = await fetch(`${appState.origin}/api/v1/tasks/${tid}`, { method: "DELETE", headers: authHeaders() });
          if (!r.ok) throw new Error(await parseErrorResponse(r));
          if (appState.modalTaskId === tid) closeTaskDetailModal();
          toast("已删除任务", "ok");
          refreshTasks();
          refreshAllStatus();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
  }

  function stopTaskModalPolling() {
    if (appState.modalPollTimer) {
      clearInterval(appState.modalPollTimer);
      appState.modalPollTimer = null;
    }
    const pill = $("taskModalLivePill");
    if (pill) pill.classList.add("hidden");
  }

  function closeTaskDetailModal() {
    stopTaskModalPolling();
    const modal = $("taskDetailModal");
    if (modal) {
      modal.querySelectorAll("video, audio").forEach((m) => {
        try { m.pause(); } catch {}
      });
      modal.classList.add("hidden");
    }
    appState.modalTaskId = null;
    appState.modalTaskData = null;
  }

  async function openTaskDetailModal(taskId) {
    if (!taskId) return;
    stopTaskModalPolling();
    appState.modalTaskId = taskId;
    const modal = $("taskDetailModal");
    modal.classList.remove("hidden");
    const bodyEl = $("taskModalBody");
    if (bodyEl) bodyEl.scrollTop = 0;

    const cached = appState.tasksList.find((x) => x.task_id === taskId);
    if (cached) {
      appState.modalTaskData = cached;
      renderTaskDetailModal(cached);
    } else {
      $("taskModalHeaderLeft").innerHTML = `
        <div class="task-modal-title-row">
          <span class="task-modal-title" id="taskModalTitle">任务详情</span>
          <span class="badge mono">${esc(taskId)}</span>
        </div>
      `;
      $("taskModalBody").innerHTML = `
        <div class="modal-running-box">
          <div class="gemini-loader-bar"></div>
          <div style="font-size:13.5px;color:var(--text-muted)">正在拉取任务执行过程与生成记录...</div>
        </div>
      `;
      $("taskModalFoot").innerHTML = `
        <span></span>
        <button type="button" class="btn sm" id="btnModalFootClose">关闭</button>
      `;
      if ($("btnModalFootClose")) $("btnModalFootClose").addEventListener("click", closeTaskDetailModal);
    }

    await fetchAndRenderTaskModal(taskId);
  }

  async function fetchAndRenderTaskModal(taskId, silent = false) {
    if (!taskId || appState.modalTaskId !== taskId) return;
    try {
      const task=await readTask(taskId);
      if (appState.modalTaskId !== taskId || (appState.modalTaskData?.task_id===taskId && (appState.modalTaskData.seq || 0)>(task.seq || 0))) return;
      appState.modalTaskData = task;
      const idx = appState.tasksList.findIndex((x) => x.task_id === taskId);
      if (idx >= 0) appState.tasksList[idx] = task;
      renderTaskDetailModal(task);

      const active = task.status === "queued" || task.status === "running";
      const livePill = $("taskModalLivePill");
      if (active) {
        if (livePill) livePill.classList.remove("hidden");
        if (!appState.modalPollTimer) {
          appState.modalPollTimer = setInterval(() => {
            if (!document.hidden && appState.modalTaskId === taskId) {
              fetchAndRenderTaskModal(taskId, true);
            }
          }, 2000);
        }
      } else {
        stopTaskModalPolling();
        if (appState.route === "tasks") renderTasksTable();
      }
    } catch (err) {
      if (appState.modalTaskId!==taskId) return;
      if (!appState.modalPollTimer) appState.modalPollTimer=setInterval(()=>fetchAndRenderTaskModal(taskId,true),2000);
      const pill=$("taskModalLivePill");
      if (pill) { pill.classList.remove("hidden"); pill.textContent="连接中断，正在重试"; }
      if (!silent) {
        $("taskModalBody").innerHTML = `<div class="err-banner">加载任务详情失败：${esc(err.message)}</div>`;
      }
    }
  }

  function buildTaskMediaPreviewHtml(task) {
    const st = task.status;
    if (st === "queued" || st === "running") {
      const info = computeLiveStageInfo(task);
      return `
        <div class="modal-section">
          <div class="modal-section-head">
            <span class="modal-section-title">实时执行状态</span>
            <span class="badge warn">${esc(statusMeta(st).label)}</span>
          </div>
          <div class="modal-running-box">
            <div class="timer-mono">${task.elapsed_sec != null ? `${task.elapsed_sec}s` : "--"}</div>
            ${renderLiveRunProgressHtml(info.text, info.pct)}
            <button type="button" class="btn sm danger-soft" data-modal-cancel-task="${esc(task.task_id)}">停止该任务</button>
          </div>
        </div>
      `;
    }

    if (st === "cancelled") {
      return `
        <div class="modal-section">
          <div class="modal-section-head">
            <span class="modal-section-title">任务执行状态</span>
            <span class="badge cancelled">已手动停止</span>
          </div>
          <div class="modal-running-box" style="padding:18px 20px">
            <div style="font-size:13.5px;color:var(--text-secondary)">该任务已由用户手动取消，完整排队与中断过程记录见下方时间线。</div>
          </div>
        </div>
      `;
    }

    if (st === "failed") {
      const err = task.error || {};
      const code = err.code || "execution_error";
      const message = err.message || "任务执行失败（无详细错误消息）";
      return `
        <div class="modal-section">
          <div class="modal-section-head">
            <span class="modal-section-title">执行报错信息</span>
            <span class="badge err mono">${esc(code)}</span>
          </div>
          <div class="err-banner">[${esc(code)}] ${esc(message)}</div>
          ${err.details ? renderMarkdownJsonBox("错误堆栈与细节", err.details) : ""}
        </div>
      `;
    }

    const d = task.result || {};
    let previewBody = "";

    // 1. MiniMax-H3 或任何带视频 URL 的产物直接内嵌播放
    const isVideoResult = task.model === "minimax_h3" || (typeof d.url === "string" && /\.(mp4|webm)(\?|$)/i.test(d.url));
    if (isVideoResult && d.url) {
      const videoSrc = resolveMediaUrl(d.url);
      const fmt = (d.output_format || "mp4").toUpperCase();
      previewBody = `
        <div class="result-bar">
          <div class="row-inline">
            ${d.width && d.height ? `<span class="meta-chip">${d.width}×${d.height}</span>` : ""}
            ${d.frame_length ? `<span class="meta-chip">${d.frame_length} 帧 · ${d.fps || 24}fps</span>` : ""}
            ${d.duration_sec != null ? `<span class="meta-chip">${d.duration_sec}s</span>` : ""}
            ${d.steps ? `<span class="meta-chip">${d.steps} 步</span>` : ""}
            ${d.seed != null ? `<span class="meta-chip">seed ${d.seed}</span>` : ""}
            ${d.enable_audio != null ? `<span class="meta-chip">${d.enable_audio ? "含原生音频" : "无音频"}</span>` : ""}
          </div>
          <div class="row-inline">
            <a class="btn sm" href="${esc(videoSrc)}" target="_blank" rel="noopener">新窗口打开</a>
            <a class="btn sm primary" href="${esc(videoSrc)}" target="_blank" rel="noopener" download="${esc(d.filename || `video.${fmt.toLowerCase()}`)}">下载 ${esc(fmt)}</a>
          </div>
        </div>
        <video class="modal-preview-video" controls playsinline preload="metadata" src="${esc(videoSrc)}"></video>
      `;
    } else if (task.model === "flux3_klein" && Array.isArray(d.images) && d.images.length) {
      previewBody = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="meta-chip">共 ${d.images.length} 张</span>
            ${d.num_inference_steps ? `<span class="meta-chip">${d.num_inference_steps} steps</span>` : ""}
            ${d.reference_count != null ? `<span class="meta-chip">参考图 ${d.reference_count} 张</span>` : ""}
          </div>
        </div>
        <div class="image-grid">
          ${d.images.map((im) => {
            const imgSrc = resolveMediaUrl(im.url);
            return `
              <div class="image-tile">
                <img src="${esc(imgSrc)}" alt="${esc(im.filename || "")}" />
                <div class="image-tile-bar">
                  <span class="mono">${im.width}×${im.height} · seed ${im.seed}</span>
                  <div class="row-inline">
                    <button type="button" class="btn sm tonal" data-modal-pipe-h3="${esc(imgSrc)}">送 H3 首帧</button>
                    <a class="btn sm primary" href="${esc(imgSrc)}" target="_blank" rel="noopener" download="${esc(im.filename || "image.png")}">下载</a>
                  </div>
                </div>
              </div>
            `;
          }).join("")}
        </div>
      `;
    } else if (task.model === "bs_roformer" && Array.isArray(d.stems) && d.stems.length) {
      previewBody = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="meta-chip">${esc((d.output_format || "wav").toUpperCase())}</span>
            ${d.sample_rate ? `<span class="meta-chip">${d.sample_rate} Hz</span>` : ""}
            <span class="meta-chip">共 ${d.stems.length} 轨</span>
          </div>
        </div>
        ${d.stems.map((s) => {
          const audioSrc = resolveMediaUrl(s.url);
          return `
            <div class="stem-card">
              <div class="field-head">
                <span class="field-label">${esc(s.stem)}</span>
                <a class="btn sm primary" href="${esc(audioSrc)}" target="_blank" rel="noopener" download="${esc(s.filename || "stem.wav")}">下载音轨</a>
              </div>
              <audio controls src="${esc(audioSrc)}"></audio>
            </div>
          `;
        }).join("")}
      `;
    } else if (task.model === "hy_mt3") {
      const list = Array.isArray(d.translations) ? d.translations : [];
      const textOut = list.length <= 1 ? (d.translated_text ?? list[0] ?? "") : list.join("\n");
      previewBody = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="meta-chip">${esc(d.source_lang || "自动检测")} · 目标 ${esc(d.target_lang || "--")}</span>
            <span class="meta-chip">共 ${d.count || list.length || 1} 条</span>
          </div>
          <button type="button" class="btn sm primary" data-modal-copy-text="1">复制译文</button>
        </div>
        ${list.length > 1
          ? `<div class="doc-card"><div class="table-scroll"><table class="data-table"><thead><tr><th style="width:48px">#</th><th>译文</th></tr></thead><tbody>${list.map((t, i) => `<tr><td class="mono">${i + 1}</td><td>${esc(t)}</td></tr>`).join("")}</tbody></table></div></div>`
          : `<div class="text-result-box">${esc(textOut)}</div>`}
      `;
    } else if (task.model === "qwen3_asr" || task.model === "qwen3_aligner") {
      const chips = task.model === "qwen3_asr" ? (d.timestamps || []) : (d.alignments || []);
      previewBody = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="meta-chip">${esc(d.language || d.requested_language || "auto")}</span>
            ${d.granularity ? `<span class="meta-chip">${esc(d.granularity)}</span>` : ""}
            ${chips.length ? `<span class="meta-chip">${chips.length} 个时间单元</span>` : ""}
          </div>
          <div class="row-inline">
            ${d.srt ? `<button type="button" class="btn sm" data-modal-dl-srt="1">导出 SRT</button>` : ""}
            ${d.vtt ? `<button type="button" class="btn sm" data-modal-dl-vtt="1">导出 VTT</button>` : ""}
            <button type="button" class="btn sm primary" data-modal-copy-text="1">复制文本</button>
          </div>
        </div>
        <div class="text-result-box">${esc(d.text || "")}</div>
        ${chips.length ? `<div class="ts-chips">${chips.slice(0, 120).map((t) => `<span class="ts-chip"><span>${esc(t.text)}</span><span class="ts-time">${Number(t.start_time).toFixed(2)}–${Number(t.end_time ?? t.start_time).toFixed(2)}s</span></span>`).join("")}${chips.length > 120 ? `<span class="meta-chip">其余 ${chips.length - 120} 项见下方 JSON</span>` : ""}</div>` : ""}
      `;
    }

    if (!previewBody) return "";
    return `
      <div class="modal-section">
        <div class="modal-section-head">
          <span class="modal-section-title">生成产物预览</span>
          <span class="badge ok">已落盘就绪</span>
        </div>
        <div class="modal-preview-shell">${previewBody}</div>
      </div>
    `;
  }

  function renderTaskDetailModal(task) {
    const spec = MODELS[task.model];
    const st = statusMeta(task.status);
    const modeLabel = task.mode === "sync" ? "同步调用" : "异步队列";

    $("taskModalHeaderLeft").innerHTML = `
      <span class="task-modal-avatar">
        ${spec ? `<img class="vendor-logo" style="width:26px;height:26px" src="${esc(spec.logo)}" alt="" />` : `<span class="mono">AI</span>`}
      </span>
      <div style="min-width:0">
        <div class="task-modal-title-row">
          <span class="task-modal-title" id="taskModalTitle">${esc(spec ? spec.shortName : task.model)}</span>
          <span class="badge ${st.cls}">${esc(st.label)}</span>
          <span class="task-mode-tag ${task.mode === "sync" ? "sync" : ""}">${esc(modeLabel)}</span>
        </div>
        <div class="task-modal-sub">
          <button type="button" class="copy-id-chip" id="btnCopyModalTaskId" title="点击复制 Task ID">ID: ${esc(task.task_id)}</button>
          <span>创建于 ${fmtTime(task.created_at)}</span>
          ${task.finished_at ? `<span>· 完成于 ${fmtTime(task.finished_at)}</span>` : ""}
        </div>
      </div>
    `;

    // 4 格摘要卡：接口端点 / 耗时 / 显存变化 / 内存变化
    const snapBefore = (task.vram_snapshot && task.vram_snapshot.before) || null;
    const snapAfter = (task.vram_snapshot && task.vram_snapshot.after) || null;
    const ep = task.endpoint || (spec ? `POST ${spec.endpoint}` : "--");

    let vramVal = "无 CUDA 显存";
    let vramSub = "本地 CPU 环境";
    if (snapBefore && Number(snapBefore.vram_total_gb || 0) > 0) {
      const b = Number(snapBefore.vram_used_gb || 0).toFixed(2);
      const tot = Number(snapBefore.vram_total_gb || 0).toFixed(1);
      if (snapAfter) {
        const a = Number(snapAfter.vram_used_gb || 0).toFixed(2);
        vramVal = `${b} → ${a} GB`;
      } else {
        vramVal = `${b} / ${tot} GB`;
      }
      vramSub = `${snapBefore.gpu_name || "GPU"} · 总计 ${tot} GB`;
    }

    let ramVal = "--";
    let ramSub = "暂无内存快照";
    if (snapBefore && Number(snapBefore.ram_total_gb || 0) > 0) {
      const b = Number(snapBefore.ram_used_gb || 0).toFixed(2);
      const tot = Number(snapBefore.ram_total_gb || 0).toFixed(1);
      if (snapAfter) {
        const a = Number(snapAfter.ram_used_gb || 0).toFixed(2);
        ramVal = `${b} → ${a} GB`;
      } else {
        ramVal = `${b} / ${tot} GB`;
      }
      const vramAfter = (snapAfter && Array.isArray(snapAfter.vram_models) && snapAfter.vram_models.length)
        ? snapAfter.vram_models
        : (snapBefore && Array.isArray(snapBefore.vram_models) && snapBefore.vram_models.length
          ? snapBefore.vram_models
          : ((snapAfter && snapAfter.resident_model) ? [snapAfter.resident_model] : (snapBefore.resident_model ? [snapBefore.resident_model] : [])));
      const vramAfterText = vramAfter.map((mid) => (MODELS[mid] ? MODELS[mid].railName : mid)).join("、");
      ramSub = `总计 ${tot} GB${vramAfterText ? ` · 显存驻留 ${vramAfterText}` : ""}`;
    }

    const waitSec = task.started_at && task.created_at
      ? Math.max(0, task.started_at - task.created_at).toFixed(2)
      : null;
    const kpiHtml = `
      <div class="modal-kpi-grid">
        <div class="modal-kpi-card">
          <div class="modal-kpi-label">请求接口</div>
          <div class="modal-kpi-val mono" title="${esc(ep)}">${esc(ep)}</div>
          <div class="modal-kpi-sub">${esc(modeLabel)} · ${esc(spec ? spec.vendor : task.model)}</div>
        </div>
        <div class="modal-kpi-card">
          <div class="modal-kpi-label">执行耗时</div>
          <div class="modal-kpi-val tabular">${task.elapsed_sec != null ? `${task.elapsed_sec} s` : "--"}</div>
          <div class="modal-kpi-sub">${waitSec !== null ? `排队 ${waitSec}s · ` : ""}起 ${fmtTime(task.started_at)}</div>
        </div>
        <div class="modal-kpi-card">
          <div class="modal-kpi-label">显存变化 (VRAM)</div>
          <div class="modal-kpi-val tabular">${esc(vramVal)}</div>
          <div class="modal-kpi-sub" title="${esc(vramSub)}">${esc(vramSub)}</div>
        </div>
        <div class="modal-kpi-card">
          <div class="modal-kpi-label">内存变化 (RAM)</div>
          <div class="modal-kpi-val tabular">${esc(ramVal)}</div>
          <div class="modal-kpi-sub" title="${esc(ramSub)}">${esc(ramSub)}</div>
        </div>
      </div>
    `;

    // 产物预览（视频/图片/音频/译文/时间戳/报错）
    const previewHtml = buildTaskMediaPreviewHtml(task);

    // 纵向执行过程时间线
    const events = Array.isArray(task.timeline) && task.timeline.length
      ? task.timeline
      : [
          {
            ts: task.created_at,
            elapsed_sec: 0,
            stage: "任务创建",
            status: "info",
            message: `任务已创建（状态：${st.label}）`,
          },
        ];
    const timelineHtml = `
      <div class="modal-section">
        <div class="modal-section-head">
          <span class="modal-section-title">请求执行过程记录</span>
          <span class="badge">${events.length} 个阶段节点</span>
        </div>
        <div class="timeline-card">
          <ul class="timeline-list">
            ${events.map((ev) => `
              <li class="timeline-item">
                <span class="timeline-dot ${esc(ev.status || "info")}"></span>
                <div class="timeline-row-top">
                  <span class="timeline-stage">${esc(ev.stage || "执行节点")}</span>
                  <span class="timeline-meta">
                    <span class="timeline-delta">+${Number(ev.elapsed_sec || 0).toFixed(2)}s</span>
                    <span>${fmtTime(ev.ts)}</span>
                  </span>
                </div>
                <div class="timeline-msg">${esc(ev.message || "")}</div>
              </li>
            `).join("")}
          </ul>
        </div>
      </div>
    `;

    // 请求完整参数（Markdown 规范 json 代码框）
    const reqObj = task.request_details && Object.keys(task.request_details).length
      ? task.request_details
      : (task.params_summary || {});
    const reqJsonHtml = `
      <div class="modal-section">
        <div class="modal-section-head">
          <span class="modal-section-title">请求所有参数细节</span>
        </div>
        ${renderMarkdownJsonBox("请求参数 (Request Payload)", reqObj, { collapsible: true, collapsed: false })}
      </div>
    `;

    // 生成所有细节记录（Markdown 规范 json 代码框）
    let outJsonHtml = "";
    if (task.result && Object.keys(task.result).length) {
      outJsonHtml = `
        <div class="modal-section">
          <div class="modal-section-head">
            <span class="modal-section-title">生成结果完整记录</span>
          </div>
          ${renderMarkdownJsonBox("响应数据 (Response Result)", task.result, { collapsible: true, collapsed: false })}
        </div>
      `;
    } else if (task.error) {
      outJsonHtml = `
        <div class="modal-section">
          <div class="modal-section-head">
            <span class="modal-section-title">错误对象完整记录</span>
          </div>
          ${renderMarkdownJsonBox("错误响应 (Error Payload)", task.error, { collapsible: true, collapsed: false })}
        </div>
      `;
    }

    const snapJsonHtml = task.vram_snapshot && Object.keys(task.vram_snapshot).length
      ? `
        <div class="modal-section">
          ${renderMarkdownJsonBox("执行前后显存与内存快照 (Resource Snapshot)", task.vram_snapshot, { collapsible: true, collapsed: true })}
        </div>
      `
      : "";

    const bodyEl = $("taskModalBody");
    bodyEl.innerHTML = `${kpiHtml}${previewHtml}${timelineHtml}${reqJsonHtml}${outJsonHtml}${snapJsonHtml}`;
    bindMarkdownCodeBlocks(bodyEl);

    // 弹窗内部交互绑定
    if ($("btnCopyModalTaskId")) {
      $("btnCopyModalTaskId").addEventListener("click", () => copyText(task.task_id));
    }
    bodyEl.querySelectorAll("[data-modal-cancel-task]").forEach((btn) => {
      btn.addEventListener("click", () => cancelTask(btn.dataset.modalCancelTask));
    });
    bodyEl.querySelectorAll("[data-modal-pipe-h3]").forEach((btn) => {
      btn.addEventListener("click", () => {
        appState.forms.minimax_h3.first_frame = {
          mode: "url",
          url: btn.dataset.modalPipeH3,
          base64: "",
          file: null,
          previewUrl: "",
        };
        closeTaskDetailModal();
        navigate("minimax_h3", true);
        toast("已填入 MiniMax-H3 首帧", "ok");
      });
    });
    const copyTxtBtn = bodyEl.querySelector("[data-modal-copy-text]");
    if (copyTxtBtn && task.result) {
      copyTxtBtn.addEventListener("click", () => {
        const d = task.result;
        const txt = d.translated_text ?? (Array.isArray(d.translations) ? d.translations.join("\n") : (d.text || ""));
        copyText(txt);
      });
    }
    const dlSrtBtn = bodyEl.querySelector("[data-modal-dl-srt]");
    if (dlSrtBtn && task.result && task.result.srt) {
      dlSrtBtn.addEventListener("click", () => downloadTextFile(`${task.model}_${task.task_id}.srt`, task.result.srt));
    }
    const dlVttBtn = bodyEl.querySelector("[data-modal-dl-vtt]");
    if (dlVttBtn && task.result && task.result.vtt) {
      dlVttBtn.addEventListener("click", () => downloadTextFile(`${task.model}_${task.task_id}.vtt`, task.result.vtt));
    }

    // 底部操作栏
    const pollUrl = task.poll_url || `${appState.origin}/api/v1/tasks/${task.task_id}`;
    const canCancel = task.status === "queued" || task.status === "running";
    const canOpenWs = Boolean(MODELS[task.model] && (task.status === "succeeded" || task.status === "failed"));
    $("taskModalFoot").innerHTML = `
      <div class="row-inline" style="min-width:0">
        <span class="mono" style="font-size:12px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:440px" title="${esc(pollUrl)}">${esc(pollUrl)}</span>
        <button type="button" class="btn sm ghost" id="btnCopyModalPollUrl">复制查询链接</button>
      </div>
      <div class="row-inline">
        ${canCancel ? `<button type="button" class="btn sm danger-soft" id="btnModalCancelTask">停止任务</button>` : ""}
        ${canOpenWs ? `<button type="button" class="btn sm tonal" id="btnModalOpenWorkspace">载入工作台</button>` : ""}
        <button type="button" class="btn sm primary" id="btnModalFootClose">关闭</button>
      </div>
    `;
    if ($("btnCopyModalPollUrl")) {
      $("btnCopyModalPollUrl").addEventListener("click", () => copyText(pollUrl));
    }
    if ($("btnModalCancelTask")) {
      $("btnModalCancelTask").addEventListener("click", () => cancelTask(task.task_id));
    }
    if ($("btnModalFootClose")) {
      $("btnModalFootClose").addEventListener("click", closeTaskDetailModal);
    }
    if ($("btnModalOpenWorkspace")) {
      $("btnModalOpenWorkspace").addEventListener("click", () => {
        if (isRunActive(appState.runs[task.model])) {
          toast("该模型的工作台有进行中的任务，请在此查看历史结果");
          return;
        }
        if (task.status === "succeeded") {
          appState.runs[task.model] = {
            status: "succeeded",
            startedAt: Date.now(),
            taskId: task.task_id,
            data: task.result,
            rawText: null,
            rawFormat: null,
            error: null,
          };
        } else {
          const errMsg = task.error
            ? `[${task.error.code || "error"}] ${task.error.message || "任务执行失败"}${task.error.details ? `\n${JSON.stringify(task.error.details, null, 2)}` : ""}`
            : "任务执行失败";
          appState.runs[task.model] = {
            status: "failed",
            startedAt: Date.now(),
            taskId: task.task_id,
            data: null,
            rawText: null,
            rawFormat: null,
            error: errMsg,
          };
        }
        closeTaskDetailModal();
        navigate(task.model, true);
      });
    }
  }

  /* ================= Tab 与全局绑定 ================= */
  function setOutputTab(tab) {
    appState.outTab = tab;
    document.querySelectorAll("[data-out-tab]").forEach((b) => b.classList.toggle("active", b.dataset.outTab === tab));
    $("pane-result").classList.toggle("hidden", tab !== "result");
    $("pane-api").classList.toggle("hidden", tab !== "api");
    $("btnToggleSettings").classList.toggle("hidden", tab !== "result");
    if (tab === "api" && MODELS[appState.route]) renderCodeSnippet(appState.route);
  }

  function bindGlobalEvents() {
    $("brandHomeBtn").addEventListener("click", () => navigate("overview"));
    $("topStatusChip").addEventListener("click", () => navigate("overview"));

    $("btnToggleSettings").addEventListener("click", () => {
      appState.settingsOpen = !appState.settingsOpen;
      $("wsSettingsCol").classList.toggle("collapsed", !appState.settingsOpen);
      $("btnToggleSettings").classList.toggle("active", appState.settingsOpen);
    });

    $("apiKeyInput").addEventListener("input", (e) => {
      appState.apiKey = e.target.value.trim();
      try {
        if (appState.apiKey) localStorage.setItem(STORAGE_KEY, appState.apiKey);
        else localStorage.removeItem(STORAGE_KEY);
      } catch {}
      if (MODELS[appState.route]) renderCodeSnippet(appState.route);
    });

    $("apiKeyInput").addEventListener("change", () => {
      restoreActiveTasks();
      refreshAllStatus();
    });
    let keyRefreshTimer;
    window.addEventListener("storage", (event) => {
      if (event.key !== STORAGE_KEY && event.key !== null) return;
      initAuth();
      clearTimeout(keyRefreshTimer);
      keyRefreshTimer = setTimeout(() => {restoreActiveTasks(); refreshAllStatus();}, 250);
    });

    $("btnToggleKey").addEventListener("click", () => {
      const el = $("apiKeyInput");
      el.type = el.type === "password" ? "text" : "password";
    });

    $("btnUnloadOverview").addEventListener("click", () => unloadVram(null));
    $("btnUnloadRamOverview").addEventListener("click", () => unloadRam(null));
    $("btnRefreshOverview").addEventListener("click", () => refreshAllStatus(true, true));
    $("btnCopyOrigin").addEventListener("click", () => copyText(appState.origin));

    document.querySelectorAll(".sidebar .nav-item[data-route]").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.dataset.route));
    });

    document.querySelectorAll("[data-out-tab]").forEach((btn) => {
      btn.addEventListener("click", () => setOutputTab(btn.dataset.outTab));
    });

    $("wsEndpointCopyBtn").addEventListener("click", () => {
      const spec = MODELS[appState.route];
      if (spec) copyText(`${appState.origin}${spec.endpoint}`);
    });

    $("codeLangTabs").querySelectorAll("[data-code-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        appState.codeLang = btn.dataset.codeLang;
        $("codeLangTabs").querySelectorAll("[data-code-lang]").forEach((b) => b.classList.toggle("active", b.dataset.codeLang === appState.codeLang));
        if (MODELS[appState.route]) renderCodeSnippet(appState.route);
      });
    });

    $("btnCopyCode").addEventListener("click", () => copyText($("wsCodeSnippet").textContent || ""));
    $("btnCopySampleResp").addEventListener("click", () => copyText($("wsSampleResp").textContent || ""));

    $("btnResetModel").addEventListener("click", () => {
      const id = appState.route;
      if (!MODELS[id]) return;
      appState.forms[id] = defaultFormState()[id];
      renderModelWorkspace(id);
      toast("已恢复默认参数", "ok");
    });

    $("taskFilterGroup").querySelectorAll("[data-task-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        appState.taskFilter = btn.dataset.taskFilter;
        $("taskFilterGroup").querySelectorAll("[data-task-filter]").forEach((b) => b.classList.toggle("active", b.dataset.taskFilter === appState.taskFilter));
        refreshTasks();
      });
    });

    $("btnRefreshTasks").addEventListener("click", refreshTasks);

    $("btnCloseTaskModal").addEventListener("click", closeTaskDetailModal);
    $("btnRefreshTaskModal").addEventListener("click", () => {
      if (appState.modalTaskId) fetchAndRenderTaskModal(appState.modalTaskId, false);
    });
    $("taskDetailModal").addEventListener("click", (e) => {
      if (e.target === $("taskDetailModal")) closeTaskDetailModal();
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && appState.modalTaskId) {
        e.preventDefault();
        closeTaskDetailModal();
        return;
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && MODELS[appState.route] && !appState.modalTaskId) {
        e.preventDefault();
        runCurrentModel();
      }
    });
  }

  initAuth();
  renderSidebarModels();
  bindGlobalEvents();
  restoreActiveTasks();
  window.addEventListener("online",()=>{restoreActiveTasks();refreshAllStatus();});
  document.addEventListener("visibilitychange",()=>{if(!document.hidden){restoreActiveTasks();refreshAllStatus();}});
  refreshAllStatus(false, false);
  setInterval(() => {
    if (document.hidden) return;
    restoreActiveTasks();
    refreshAllStatus(false, false);
    if (appState.route === "tasks") refreshTasks();
  }, 15000);
})();

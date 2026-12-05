/* AI Studio Gateway Google Gemini 风格控制台交互逻辑 */

(() => {
  const {
    MODELS,
    MODEL_ORDER,
    MINIMAX_SAMPLERS,
    MINIMAX_SCHEDULERS,
    QWEN3_ASR_CORE_LANGS,
    QWEN3_ASR_DIALECTS,
    QWEN3_ALIGNER_LANGS,
    HY_MT3_LANGS,
    generateSnippet,
  } = window.GATEWAY_SPECS;

  const STORAGE_KEY = "aistudio_gateway_api_key";

  function defaultFormState() {
    return {
      minimax_h3: {
        prompt: "",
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
        width: 1024,
        height: 1024,
        num_inference_steps: 16,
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
        context: "",
        glossary: [],
        temperature: 0.2,
        top_p: 0.6,
        top_k: 20,
        repetition_penalty: 1.05,
        max_new_tokens: 1024,
        sync: true,
      },
      qwen3_asr: {
        audio: { mode: "file", url: "", base64: "", file: null },
        language: "auto",
        with_timestamps: true,
        max_new_tokens: 1024,
        max_inference_batch_size: 32,
        response_format: "json",
        sync: true,
      },
      qwen3_aligner: {
        audio: { mode: "file", url: "", base64: "", file: null },
        text: "",
        language: "Chinese",
        granularity: "word",
        response_format: "json",
        sync: true,
      },
      bs_roformer: {
        audio: { mode: "file", url: "", base64: "", file: null },
        output_format: "wav",
        bitrate: "320k",
        sample_rate: 44100,
        output_single_stem: "",
        normalization_threshold: 0.9,
        amplification_threshold: 0.0,
        invert_using_spec: false,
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
    forms: defaultFormState(),
    runs: {},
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
    if (file && file.type && file.type.startsWith("image/")) {
      try { obj.previewUrl = URL.createObjectURL(file); } catch {}
    }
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

  function align32(v) { return Math.max(256, Math.floor(Number(v || 256) / 32) * 32); }
  function align16(v) { return Math.max(256, Math.floor(Number(v || 256) / 16) * 16); }
  function align17k5(frames) {
    const raw = Math.max(5, Math.round(frames));
    const rem = (raw - 5) % 17;
    return rem === 0 ? raw : raw + (17 - rem);
  }

  function chevronSvg() {
    return `<svg class="adv-chevron" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="6 9 12 15 18 9"/></svg>`;
  }

  function uploadIconSvg(size = 20) {
    return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>`;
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

  /* ================= 鉴权初始化 ================= */
  function initAuth() {
    const params = new URLSearchParams(window.location.search);
    const urlKey = params.get("key");
    if (urlKey) {
      appState.apiKey = urlKey.trim();
      try { localStorage.setItem(STORAGE_KEY, appState.apiKey); } catch {}
      if (window.history && window.history.replaceState) {
        window.history.replaceState({}, document.title, window.location.pathname + window.location.hash);
      }
    } else {
      try {
        appState.apiKey = localStorage.getItem(STORAGE_KEY) || "sk-studio-8888";
      } catch {
        appState.apiKey = "sk-studio-8888";
      }
    }
    $("apiKeyInput").value = appState.apiKey;
  }

  /* ================= 纯净常驻大图标导航栏（无红点噪点） ================= */
  function renderSidebarModels() {
    const container = $("sidebarModels");
    container.innerHTML = MODEL_ORDER.map((id) => {
      const spec = MODELS[id];
      const meta = appState.modelsMeta[id];
      const isResident = Boolean(meta && meta.resident);
      const activeClass = appState.route === id ? "active" : "";
      return `
        <button type="button" class="nav-item ${activeClass}" data-route="${id}" title="${esc(spec.shortName)} · ${esc(spec.vendor)}">
          <span class="nav-pill-icon">
            <img class="vendor-logo" src="${esc(spec.logo)}" alt="${esc(spec.shortName)}" />
            ${isResident ? `<span class="nav-resident-dot" title="当前驻留显存"></span>` : ""}
          </span>
          <span class="nav-item-title">${esc(spec.railName)}</span>
        </button>
      `;
    }).join("");

    container.querySelectorAll("[data-route]").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.dataset.route));
    });
  }

  function navigate(route) {
    appState.route = route;
    document.querySelectorAll(".sidebar .nav-item[data-route]").forEach((el) => {
      el.classList.toggle("active", el.dataset.route === route);
    });
    $("view-overview").classList.toggle("hidden", route !== "overview");
    $("view-tasks").classList.toggle("hidden", route !== "tasks");
    $("view-model").classList.toggle("hidden", route === "overview" || route === "tasks");

    if (route === "overview") refreshAllStatus();
    else if (route === "tasks") refreshTasks();
    else if (MODELS[route]) renderModelWorkspace(route);
  }

  /* ================= 健康与模型状态 ================= */
  async function refreshAllStatus(showToast = false) {
    const t0 = performance.now();
    try {
      const [hRes, mRes] = await Promise.all([
        fetch(`${appState.origin}/api/v1/system/health`),
        fetch(`${appState.origin}/api/v1/system/models`),
      ]);
      if (!hRes.ok) throw new Error(`HTTP ${hRes.status}`);
      const health = await hRes.json();
      const latency = Math.round(performance.now() - t0);
      appState.health = health;

      if (mRes.ok) {
        const mData = await mRes.json();
        const map = {};
        (mData.models || []).forEach((item) => { map[item.id] = item; });
        appState.modelsMeta = map;
      }

      updateHeaderTelemetry(health);
      renderSidebarModels();
      renderOverview(health, latency);
      if (MODELS[appState.route]) updateWorkspaceStatusBadge(appState.route);
      if (showToast) toast("节点状态已刷新", "ok");
    } catch (err) {
      $("healthDot").className = "dot err";
      $("topStatusLabel").textContent = "节点离线";
      if (showToast) toast(`连接失败: ${err.message}`, "err");
    }
  }

  function updateHeaderTelemetry(h) {
    $("appVersion").textContent = `v${h.version || "3.0"}`;
    $("healthDot").className = h.busy ? "dot warn" : "dot ok";

    const total = Number(h.vram_total_gb || 0);
    const used = Number(h.vram_used_gb || 0);
    const resName = h.resident_model && MODELS[h.resident_model]
      ? MODELS[h.resident_model].railName
      : "";

    if (h.cuda_available && total > 0) {
      const gpuShort = (h.gpu_name || "GPU").replace(/^NVIDIA\s+/i, "");
      $("topStatusLabel").innerHTML = `${esc(gpuShort)} <span class="status-sep">·</span> <span class="mono">${used.toFixed(1)}/${total.toFixed(0)}G</span>${resName ? ` <span class="status-sep">·</span> <span class="status-resident-tag">${esc(resName)}</span>` : ""}`;
    } else {
      $("topStatusLabel").textContent = resName ? `本地模式 · ${resName}` : "服务在线 · 本地模式";
    }

    const activeCount = (h.queue_length || 0) + (h.running_tasks || 0);
    const badge = $("navTaskBadge");
    badge.textContent = String(activeCount);
    badge.classList.toggle("show", activeCount > 0);
  }

  function renderOverview(h, latency) {
    const hasCuda = Boolean(h.cuda_available && Number(h.vram_total_gb || 0) > 0);
    $("ovGpu").textContent = hasCuda ? h.gpu_name : "本地 CPU 环境";
    $("ovLatency").textContent = `服务在线 · 响应 ${latency} ms`;
    const total = Number(h.vram_total_gb || 0);
    const used = Number(h.vram_used_gb || 0);
    const pct = Math.min(100, Math.max(0, Number(h.vram_utilization_pct || 0)));
    $("ovVram").textContent = hasCuda ? `${used.toFixed(2)} / ${total.toFixed(2)} GB` : "无独立显存";
    $("ovVramPct").textContent = hasCuda ? `已用占比 ${pct.toFixed(1)}%` : "部署至 Colab GPU 后自动启用";
    $("ovVramBar").style.width = `${pct}%`;

    $("ovResident").textContent = h.resident_model && MODELS[h.resident_model]
      ? MODELS[h.resident_model].shortName
      : "空闲待命";
    $("ovBusy").textContent = h.busy ? `推理中: ${h.active_model || ""}` : "随时可调度";
    $("ovQueue").textContent = String((h.queue_length || 0) + (h.running_tasks || 0));
    $("ovRunning").textContent = `排队 ${h.queue_length || 0} · 运行 ${h.running_tasks || 0}`;

    const grid = $("overviewModelsGrid");
    grid.innerHTML = MODEL_ORDER.map((id) => {
      const spec = MODELS[id];
      const meta = appState.modelsMeta[id] || {};
      const statusBadge = meta.resident
        ? `<span class="badge ok">驻留显存</span>`
        : meta.disk_ready
        ? `<span class="badge accent">${esc(spec.tag)}</span>`
        : `<span class="badge">${esc(spec.tag)}</span>`;
      const vramBtn = meta.resident
        ? `<button type="button" class="btn sm ghost" data-unload-model="${id}">卸载</button>`
        : meta.disk_ready
        ? `<button type="button" class="btn sm ghost" data-preload-model="${id}">预热</button>`
        : "";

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
              ${statusBadge}
            </div>
            <p class="model-card-desc" style="margin-top:14px">${esc(spec.summary)}</p>
          </div>
          <div class="model-card-foot">
            <span class="badge mono">${meta.vram_hint_gb ? `~${meta.vram_hint_gb} GB` : spec.tag}</span>
            <div class="row-inline">
              ${vramBtn}
              <button type="button" class="btn sm tonal" data-open-model="${id}">打开</button>
            </div>
          </div>
        </div>
      `;
    }).join("");

    grid.querySelectorAll("[data-open-model]").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.dataset.openModel));
    });
    grid.querySelectorAll("[data-preload-model]").forEach((btn) => {
      btn.addEventListener("click", () => preloadModel(btn.dataset.preloadModel, btn));
    });
    grid.querySelectorAll("[data-unload-model]").forEach((btn) => {
      btn.addEventListener("click", () => unloadVram(btn.dataset.unloadModel));
    });
  }

  async function unloadVram(modelId = null) {
    try {
      const resp = await fetch(`${appState.origin}/api/v1/system/vram/unload`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(modelId ? { model: modelId } : {}),
      });
      if (!resp.ok) throw new Error(await parseErrorResponse(resp));
      toast("GPU 显存已释放", "ok");
      await refreshAllStatus();
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function preloadModel(modelId, btn) {
    if (btn) btn.disabled = true;
    toast(`正在预热 ${MODELS[modelId].shortName}...`);
    try {
      const resp = await fetch(`${appState.origin}/api/v1/system/vram/preload`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ model: modelId }),
      });
      if (!resp.ok) throw new Error(await parseErrorResponse(resp));
      const data = await resp.json();
      toast(`${MODELS[modelId].shortName} 就绪 (${data.elapsed_sec}s)`, "ok");
      await refreshAllStatus();
    } catch (err) {
      toast(err.message, "err");
      if (btn) btn.disabled = false;
    }
  }

  /* ================= 精美附件芯片与现代拖拽上传组件（零原生 file 丑按钮） ================= */
  function renderComposerAttachChips(modelId) {
    const f = appState.forms[modelId];
    const chips = [];

    if (modelId === "minimax_h3") {
      if (f.first_frame.mode === "file" && f.first_frame.file) {
        chips.push({
          label: "首帧",
          name: f.first_frame.file.name,
          size: fmtSize(f.first_frame.file.size),
          thumb: f.first_frame.previewUrl,
          clearAttr: `data-clear-media="first_frame"`,
        });
      }
      if (f.last_frame.mode === "file" && f.last_frame.file) {
        chips.push({
          label: "尾帧",
          name: f.last_frame.file.name,
          size: fmtSize(f.last_frame.file.size),
          thumb: f.last_frame.previewUrl,
          clearAttr: `data-clear-media="last_frame"`,
        });
      }
    } else if (modelId === "flux3_klein") {
      f.refs.forEach((ref, idx) => {
        if (ref.mode === "file" && ref.file) {
          chips.push({
            label: `<ref_image_${idx}>`,
            name: ref.file.name,
            size: fmtSize(ref.file.size),
            thumb: ref.previewUrl,
            clearAttr: `data-ref-del="${idx}"`,
          });
        } else if (ref.mode === "url" && ref.url.trim()) {
          chips.push({
            label: `<ref_image_${idx}>`,
            name: ref.url.trim(),
            size: "URL",
            thumb: ref.url.trim(),
            clearAttr: `data-ref-del="${idx}"`,
          });
        }
      });
    }

    if (!chips.length) return "";
    return `
      <div class="attach-chips-row">
        ${chips.map((c) => `
          <div class="attach-chip">
            ${c.thumb ? `<img class="attach-thumb" src="${esc(c.thumb)}" alt="" />` : `<span class="attach-file-icon">${uploadIconSvg(18)}</span>`}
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
        body = `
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
        `;
      } else {
        body = `
          <label class="upload-dropcard" data-drop-target="${prefix}">
            <input class="sr-file-input" type="file" accept="audio/*,video/*" data-media-file="${prefix}" />
            <span class="upload-icon-circle">${uploadIconSvg(20)}</span>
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
            ${mediaObj.previewUrl ? `<img class="attach-thumb" src="${esc(mediaObj.previewUrl)}" alt="" />` : `<span class="attach-file-icon">${uploadIconSvg(16)}</span>`}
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
            <span class="upload-icon-circle">${uploadIconSvg(16)}</span>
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

  /* ================= 左侧底部：Gemini 风格悬浮创作栏 ================= */
  function buildComposerHtml(modelId) {
    const f = appState.forms[modelId];
    const spec = MODELS[modelId];

    if (modelId === "minimax_h3") {
      return `
        ${renderComposerAttachChips(modelId)}
        <textarea class="composer-textarea" rows="3" placeholder="描述你想生成的视频画面、镜头运动与声音..." data-bind="prompt">${esc(f.prompt)}</textarea>
        <div class="composer-bar">
          <div class="composer-tools">
            <label class="tool-pill" title="上传首帧参考图">
              <input class="sr-file-input" type="file" accept="image/*" data-quick-media="first_frame" />
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
              <span>首帧图片</span>
            </label>
            <label class="tool-pill" title="上传尾帧参考图">
              <input class="sr-file-input" type="file" accept="image/*" data-quick-media="last_frame" />
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/></svg>
              <span>尾帧图片</span>
            </label>
          </div>
          <button type="button" class="btn primary" id="btnRunModel">
            <span>${esc(spec.actionLabel)}</span>
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
          </button>
        </div>
      `;
    }

    if (modelId === "flux3_klein") {
      return `
        ${renderComposerAttachChips(modelId)}
        <textarea class="composer-textarea" rows="3" placeholder="描述你想生成的图像，或结合 <ref_image_0> 输入编辑指令..." data-bind="prompt">${esc(f.prompt)}</textarea>
        <div class="composer-bar">
          <div class="composer-tools">
            <label class="tool-pill" title="添加最多 10 张本地参考图">
              <input class="sr-file-input" type="file" accept="image/*" multiple data-quick-flux-refs="1" />
              <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
              <span>添加参考图 (${f.refs.length}/10)</span>
            </label>
          </div>
          <button type="button" class="btn primary" id="btnRunModel">
            <span>${esc(spec.actionLabel)}</span>
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
          </button>
        </div>
      `;
    }

    if (modelId === "hy_mt3") {
      return `
        <div class="media-stage-head" style="margin-bottom:8px">
          <span class="field-label">${f.batchMode ? "批量字幕（每行一条，空行原样保留）" : "待翻译文本"}</span>
          <div class="segmented">
            <button type="button" class="seg-btn ${!f.batchMode ? "active" : ""}" data-action="mt-mode" data-val="single">单条文本</button>
            <button type="button" class="seg-btn ${f.batchMode ? "active" : ""}" data-action="mt-mode" data-val="batch">批量字幕</button>
          </div>
        </div>
        ${
          !f.batchMode
            ? `<textarea class="composer-textarea" rows="4" placeholder="粘贴或输入待翻译内容..." data-bind="text">${esc(f.text)}</textarea>`
            : `<textarea class="composer-textarea" rows="4" placeholder="每行一条文本，批量并行翻译..." data-bind="textsRaw">${esc(f.textsRaw)}</textarea>`
        }
        <div class="composer-bar">
          <span class="field-hint">译为 ${esc(f.target_lang)} · 术语表 ${f.glossary.filter((g) => g.k && g.v).length} 条</span>
          <button type="button" class="btn primary" id="btnRunModel">
            <span>${esc(spec.actionLabel)}</span>
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
          </button>
        </div>
      `;
    }

    const extraText = modelId === "qwen3_aligner"
      ? `<textarea class="composer-textarea" rows="3" style="margin-top:8px;padding-top:10px;border-top:1px solid rgba(0,0,0,0.06)" placeholder="粘贴已知台词或歌词原文（严格保持原词进行毫秒级时间轴对齐）..." data-bind="text">${esc(f.text)}</textarea>`
      : "";

    return `
      <div class="media-stage-box">
        ${renderStageAudioUploader(f.audio, "audio")}
        ${extraText}
      </div>
      <div class="composer-bar">
        <span class="field-hint">${modelId === "bs_roformer" ? "分离后自动生成人声与伴奏试听播放器" : "支持导出 JSON / SRT / VTT 标准字幕"}</span>
        <button type="button" class="btn primary" id="btnRunModel">
          <span>${esc(spec.actionLabel)}</span>
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>
        </button>
      </div>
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

  /* ================= 右侧规范运行参数栏 ================= */
  function buildSettingsHtml(modelId) {
    const f = appState.forms[modelId];

    if (modelId === "minimax_h3") {
      const effFrames = f.lengthMode === "frames"
        ? align17k5(f.frame_length)
        : align17k5(Number(f.duration_sec || 5) * Number(f.fps || 24));
      const presets = [["16:9", 864, 480], ["9:16", 480, 864], ["1:1", 640, 640], ["HD", 1280, 736]];

      return `
        <div class="param-group">
          <div class="group-title">画幅与时长</div>
          <div class="field">
            <div class="field-head">
              <span class="field-label">输出尺寸</span>
              <span class="field-val" id="h3SizeUnit">${align32(f.width)} × ${align32(f.height)}</span>
            </div>
            <div class="chip-group">
              ${presets.map(([lbl, w, h]) => `<button type="button" class="chip-btn ${f.width === w && f.height === h ? "active" : ""}" data-size-preset="minimax_h3:${w}:${h}">${lbl}</button>`).join("")}
            </div>
            <div class="grid-2" style="margin-top:4px">
              <input class="input mono" type="number" min="256" max="1920" step="32" value="${f.width}" data-bind="width" data-type="int" />
              <input class="input mono" type="number" min="256" max="1920" step="32" value="${f.height}" data-bind="height" data-type="int" />
            </div>
            <div class="field-hint">宽高自动对齐 32 倍数。</div>
          </div>

          <div class="field">
            <div class="field-head">
              <span class="field-label">视频长度</span>
              <div class="segmented">
                <button type="button" class="seg-btn ${f.lengthMode === "duration" ? "active" : ""}" data-action="h3-len-mode" data-val="duration">秒数</button>
                <button type="button" class="seg-btn ${f.lengthMode === "frames" ? "active" : ""}" data-action="h3-len-mode" data-val="frames">帧数</button>
              </div>
            </div>
            ${
              f.lengthMode === "duration"
                ? renderSliderField("目标时长（秒）", "duration_sec", f.duration_sec, 1, 15, 0.5, "float")
                : renderSliderField("精确帧数", "frame_length", f.frame_length, 5, 345, 17, "int")
            }
            <div class="field-hint" id="h3FramePreview">实际对齐：${effFrames} 帧（17k+5 网格，${f.fps} fps）</div>
          </div>
        </div>

        <div class="param-group">
          <div class="group-title">加速与输出</div>
          ${renderM3Switch("4 步 Turbo LoRA", "开启默认 4 步极速，关闭为 20 步标准采样", "use_turbo_lora", f.use_turbo_lora)}
          ${renderM3Switch("原生双声道音频", "关闭后跳过音频解码，仅输出静音视频", "enable_audio", f.enable_audio)}
          <div class="field">
            <span class="field-label">视频封装格式</span>
            <div class="chip-group">
              ${["mp4", "webm"].map((fmt) => `<button type="button" class="chip-btn mono ${f.output_format === fmt ? "active" : ""}" data-chip-bind="output_format:${fmt}">${fmt.toUpperCase()}</button>`).join("")}
            </div>
          </div>
        </div>

        <div class="param-group">
          <div class="group-title">首尾关键帧（选填）</div>
          ${renderCompactImageUploader("首帧 first_frame", "留空为纯文生视频", "first_frame", f.first_frame)}
          ${renderCompactImageUploader("尾帧 last_frame", "配合首帧实现起止过渡", "last_frame", f.last_frame)}
        </div>

        <details class="adv-group">
          <summary><span>高级采样设置</span>${chevronSvg()}</summary>
          <div class="adv-body">
            ${renderSliderField("LoRA 强度", "lora_strength", f.lora_strength, 0, 1.5, 0.05, "float", "", !f.use_turbo_lora)}
            ${renderSliderField("去噪强度 denoise", "denoise", f.denoise, 0.05, 1, 0.05, "float")}
            <div class="grid-2">
              <div class="field">
                <span class="field-label">帧率 fps</span>
                <input class="input mono" type="number" min="8" max="60" value="${f.fps}" data-bind="fps" data-type="float" />
              </div>
              <div class="field">
                <span class="field-label">步数 steps</span>
                <input class="input mono" type="number" min="1" max="100" placeholder="${f.use_turbo_lora ? "自动 4" : "自动 20"}" value="${esc(f.steps)}" data-bind="steps" data-type="opt-int" />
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
              <input class="input mono" type="number" min="0" placeholder="留空自动随机" value="${esc(f.seed)}" data-bind="seed" data-type="opt-int" />
            </div>
          </div>
        </details>
      `;
    }

    if (modelId === "flux3_klein") {
      const presets = [["1:1", 1024, 1024], ["16:9", 1360, 768], ["9:16", 768, 1360]];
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
                     ${ref.previewUrl ? `<img class="attach-thumb" src="${esc(ref.previewUrl)}" alt="" />` : `<span class="attach-file-icon">${uploadIconSvg(16)}</span>`}
                     <div class="attach-meta" style="flex:1">
                       <span class="attach-name">${esc(ref.file.name)}</span>
                       <span class="attach-sub">${esc(fmtSize(ref.file.size))}</span>
                     </div>
                   </div>`
                : `<label class="upload-dropcard compact">
                     <input class="sr-file-input" type="file" accept="image/*" data-ref-file="${idx}" />
                     <span class="upload-icon-circle">${uploadIconSvg(15)}</span>
                     <div class="upload-copy"><div class="upload-title" style="font-size:12.5px">选择参考图</div></div>
                   </label>`
              : ref.mode === "url"
              ? `<input class="input mono" type="url" placeholder="https://..." value="${esc(ref.url)}" data-ref-url="${idx}" />`
              : `<textarea class="textarea mono" rows="2" placeholder="data:image/png;base64,..." data-ref-b64="${idx}">${esc(ref.base64)}</textarea>`
          }
        </div>
      `).join("");

      const boxesHtml = f.layout_boxes.map((box, idx) => `
        <div class="bbox-row">
          <input class="input mono" placeholder="id" value="${esc(box.id)}" data-box-id="${idx}" />
          <input class="input mono" placeholder="y1,x1,y2,x2" value="${esc(box.bboxStr)}" data-box-coords="${idx}" />
          <button type="button" class="icon-btn danger" data-box-del="${idx}">×</button>
          <input class="input bbox-desc" placeholder="区域描述（可选）" value="${esc(box.desc)}" data-box-desc="${idx}" />
        </div>
      `).join("");

      return `
        <div class="param-group">
          <div class="group-title">画面尺寸</div>
          <div class="field">
            <div class="field-head">
              <span class="field-label">比例与分辨率</span>
              <span class="field-val" id="fluxSizeUnit">${align16(f.width)} × ${align16(f.height)}</span>
            </div>
            <div class="chip-group">
              ${presets.map(([lbl, w, h]) => `<button type="button" class="chip-btn ${f.width === w && f.height === h ? "active" : ""}" data-size-preset="flux3_klein:${w}:${h}">${lbl}</button>`).join("")}
            </div>
            <div class="grid-2" style="margin-top:4px">
              <input class="input mono" type="number" min="256" max="2048" step="16" value="${f.width}" data-bind="width" data-type="int" />
              <input class="input mono" type="number" min="256" max="2048" step="16" value="${f.height}" data-bind="height" data-type="int" />
            </div>
            <div class="field-hint">自动向下对齐 16 倍数。</div>
          </div>
        </div>

        <div class="param-group">
          <div class="group-title">生成参数</div>
          ${renderSliderField("采样步数", "num_inference_steps", f.num_inference_steps, 1, 50, 1, "int", "蒸馏版推荐 16 步。")}
          <div class="field">
            <span class="field-label">生成张数</span>
            <div class="chip-group">
              ${[1, 2, 3, 4].map((n) => `<button type="button" class="chip-btn mono ${f.num_images === n ? "active" : ""}" data-chip-bind="num_images:${n}" data-chip-type="int">${n} 张</button>`).join("")}
            </div>
          </div>
          <div class="field">
            <span class="field-label">输出格式</span>
            <div class="chip-group">
              ${["png", "webp", "jpeg"].map((fmt) => `<button type="button" class="chip-btn mono ${f.output_format === fmt ? "active" : ""}" data-chip-bind="output_format:${fmt}">${fmt.toUpperCase()}</button>`).join("")}
            </div>
          </div>
        </div>

        <div class="param-group">
          <div class="field-head">
            <span class="group-title">参考图列表 (${f.refs.length}/10)</span>
            <button type="button" class="btn sm tonal" data-action="flux-add-ref" ${f.refs.length >= 10 ? "disabled" : ""}>+ 添加 URL</button>
          </div>
          <div class="list-stack">${refsHtml || `<div class="field-hint">也可在左下角直接拖入或选择多张本地参考图。</div>`}</div>
        </div>

        <details class="adv-group">
          <summary><span>高级设置</span>${chevronSvg()}</summary>
          <div class="adv-body">
            <div class="field">
              <span class="field-label">随机种子 seed</span>
              <input class="input mono" type="number" min="0" placeholder="留空自动随机" value="${esc(f.seed)}" data-bind="seed" data-type="opt-int" />
            </div>
            ${renderSliderField("编码质量 quality", "output_quality", f.output_quality, 1, 100, 1, "int")}
            ${renderM3Switch("同步等待返回 sync", "关闭走异步排队，开启直接阻塞返回", "sync", f.sync)}
            <div class="field">
              <div class="field-head">
                <span class="field-label">布局框 layout_boxes</span>
                <button type="button" class="btn sm tonal" data-action="flux-add-box">+ 区域</button>
              </div>
              <div class="field-hint">0~1000 归一化坐标 [y1, x1, y2, x2]。</div>
              <div class="list-stack">${boxesHtml}</div>
            </div>
          </div>
        </details>
      `;
    }

    if (modelId === "hy_mt3") {
      const glossaryHtml = f.glossary.map((item, idx) => `
        <div class="kv-row">
          <input class="input mono" placeholder="原术语" value="${esc(item.k)}" data-gloss-k="${idx}" />
          <input class="input mono" placeholder="指定译法" value="${esc(item.v)}" data-gloss-v="${idx}" />
          <button type="button" class="icon-btn danger" data-gloss-del="${idx}">×</button>
        </div>
      `).join("");

      return `
        <div class="param-group">
          <div class="group-title">语种方向</div>
          <div class="field">
            <span class="field-label">源语言</span>
            <select class="select" data-bind="source_lang">
              <option value="" ${f.source_lang === "" ? "selected" : ""}>自动检测</option>
              ${renderSelectOptions(HY_MT3_LANGS, f.source_lang)}
            </select>
          </div>
          <div class="field">
            <span class="field-label">目标语言</span>
            <select class="select" data-bind="target_lang">${renderSelectOptions(HY_MT3_LANGS, f.target_lang)}</select>
          </div>
        </div>

        <div class="param-group">
          <div class="field-head">
            <span class="group-title">术语干预 glossary</span>
            <button type="button" class="btn sm tonal" data-action="mt-add-gloss">+ 词条</button>
          </div>
          <div class="list-stack">${glossaryHtml || `<div class="field-hint">可锁定专有名词的固定译法。</div>`}</div>
          <div class="field">
            <span class="field-label">背景上下文 context</span>
            <textarea class="textarea" rows="2" placeholder="可选背景设定或前文参考" data-bind="context">${esc(f.context)}</textarea>
          </div>
        </div>

        <details class="adv-group">
          <summary><span>高级解码设置</span>${chevronSvg()}</summary>
          <div class="adv-body">
            ${renderSliderField("Temperature", "temperature", f.temperature, 0, 2, 0.05, "float", "设为 0 启用确定性贪婪解码。")}
            ${renderSliderField("Top P", "top_p", f.top_p, 0.05, 1, 0.05, "float")}
            ${renderSliderField("重复惩罚", "repetition_penalty", f.repetition_penalty, 1, 2, 0.05, "float")}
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
            ${renderM3Switch("同步返回 sync", "", "sync", f.sync)}
          </div>
        </details>
      `;
    }

    if (modelId === "qwen3_asr") {
      return `
        <div class="param-group">
          <div class="group-title">识别配置</div>
          <div class="field">
            <span class="field-label">语言与中文方言</span>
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
          ${renderM3Switch("输出逐词时间戳", "选择 SRT / VTT 时自动开启时间轴对齐", "with_timestamps", f.with_timestamps)}
        </div>

        <details class="adv-group">
          <summary><span>高级设置</span>${chevronSvg()}</summary>
          <div class="adv-body">
            <div class="field">
              <span class="field-label">最大解码 Token</span>
              <input class="input mono" type="number" min="64" max="8192" step="64" value="${f.max_new_tokens}" data-bind="max_new_tokens" data-type="int" />
            </div>
            <div class="field">
              <span class="field-label">推理微批大小</span>
              <input class="input mono" type="number" min="1" max="128" value="${f.max_inference_batch_size}" data-bind="max_inference_batch_size" data-type="int" />
            </div>
            ${renderM3Switch("同步返回 sync", "", "sync", f.sync)}
          </div>
        </details>
      `;
    }

    if (modelId === "qwen3_aligner") {
      return `
        <div class="param-group">
          <div class="group-title">对齐配置</div>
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
          <summary><span>高级设置</span>${chevronSvg()}</summary>
          <div class="adv-body">
            ${renderM3Switch("同步返回 sync", "", "sync", f.sync)}
          </div>
        </details>
      `;
    }

    const lossy = f.output_format === "mp3" || f.output_format === "m4a";
    return `
      <div class="param-group">
        <div class="group-title">输出格式与轨道</div>
        <div class="field">
          <span class="field-label">音频格式</span>
          <div class="chip-group">
            ${["wav", "flac", "mp3", "m4a"].map((fmt) => `<button type="button" class="chip-btn mono ${f.output_format === fmt ? "active" : ""}" data-chip-bind="output_format:${fmt}">${fmt.toUpperCase()}</button>`).join("")}
          </div>
        </div>
        <div class="field">
          <span class="field-label">导出轨道</span>
          <div class="chip-group">
            <button type="button" class="chip-btn ${f.output_single_stem === "" ? "active" : ""}" data-chip-bind="output_single_stem:">双轨全出</button>
            <button type="button" class="chip-btn ${f.output_single_stem === "Vocals" ? "active" : ""}" data-chip-bind="output_single_stem:Vocals">仅人声</button>
            <button type="button" class="chip-btn ${f.output_single_stem === "Instrumental" ? "active" : ""}" data-chip-bind="output_single_stem:Instrumental">仅伴奏</button>
          </div>
        </div>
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
        ${renderM3Switch("同步返回 sync", "长音频建议关闭，走异步任务防超时", "sync", f.sync)}
      </div>

      <details class="adv-group">
        <summary><span>高级音质与 MDXC 设置</span>${chevronSvg()}</summary>
        <div class="adv-body">
          ${renderSliderField("峰值归一化", "normalization_threshold", f.normalization_threshold, 0.1, 1, 0.05, "float")}
          ${renderSliderField("低音量放大", "amplification_threshold", f.amplification_threshold, 0, 1, 0.05, "float")}
          ${renderSliderField("切片重叠 overlap", "overlap", f.overlap, 2, 50, 1, "int", "越大分离越细腻，耗时同步增加。")}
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

  /* ================= 载荷构建 ================= */
  function buildRequestBundle(modelId, forCode = false) {
    const f = appState.forms[modelId];
    const payload = {};
    const files = [];
    let isAsync = false;

    if (modelId === "minimax_h3") {
      isAsync = true;
      payload.prompt = f.prompt.trim() || (forCode ? "A cinematic tracking shot of a sports car at night." : "");
      payload.width = align32(f.width);
      payload.height = align32(f.height);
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
      payload.width = align16(f.width);
      payload.height = align16(f.height);
      payload.num_inference_steps = Number(f.num_inference_steps);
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
        const nums = b.bboxStr.split(/[,\s]+/).filter(Boolean).map(Number);
        if (nums.length === 4 && nums.every((n) => Number.isFinite(n))) {
          const obj = { id: b.id.trim(), bbox: nums };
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

  /* ================= 工作台渲染与绑定 ================= */
  function updateWorkspaceStatusBadge(modelId) {
    const meta = appState.modelsMeta[modelId];
    const badge = $("wsStatusBadge");
    if (!meta) { badge.className = "badge"; badge.textContent = "检测中"; return; }
    if (meta.resident) { badge.className = "badge ok"; badge.textContent = "驻留显存"; }
    else if (meta.disk_ready) { badge.className = "badge accent"; badge.textContent = "磁盘就绪"; }
    else { badge.className = "badge"; badge.textContent = "待挂载权重"; }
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
    updateWorkspaceStatusBadge(modelId);

    $("wsSettingsCol").classList.toggle("collapsed", !appState.settingsOpen);
    $("btnToggleSettings").classList.toggle("active", appState.settingsOpen);

    const prevOpen = $("wsSettingsRoot").querySelector("details.adv-group")?.open || false;
    $("wsComposerRoot").innerHTML = buildComposerHtml(modelId);
    $("wsSettingsRoot").innerHTML = buildSettingsHtml(modelId);
    const det = $("wsSettingsRoot").querySelector("details.adv-group");
    if (det && prevOpen) det.open = true;

    bindWorkspaceEvents(modelId);
    renderApiDocs(modelId);
    renderResultPanel(modelId);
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

    const runBtn = $("btnRunModel");
    if (runBtn) runBtn.addEventListener("click", runCurrentModel);

    // 整个悬浮创作框支持拖放文件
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
      } else if (["qwen3_asr", "qwen3_aligner", "bs_roformer"].includes(modelId)) {
        f.audio.mode = "file";
        setMediaFile(f.audio, dropped[0]);
        renderModelWorkspace(modelId);
      }
    });

    // 独立拖放区
    scope.querySelectorAll("[data-drop-target]").forEach((el) => {
      const prefix = el.dataset.dropTarget;
      bindDropZone(el, (dropped) => {
        f[prefix].mode = "file";
        setMediaFile(f[prefix], dropped[0]);
        renderModelWorkspace(modelId);
      });
    });

    // 底部快捷上传首/尾帧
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

    // FLUX.3 底部快捷批量选本地参考图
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

    // 清除单媒体附件
    scope.querySelectorAll("[data-clear-media]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setMediaFile(f[btn.dataset.clearMedia], null);
        renderModelWorkspace(modelId);
      });
    });

    scope.querySelectorAll("[data-size-preset]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [, w, h] = btn.dataset.sizePreset.split(":");
        f.width = parseInt(w, 10);
        f.height = parseInt(h, 10);
        renderModelWorkspace(modelId);
      });
    });

    scope.querySelectorAll("[data-chip-bind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const idx = btn.dataset.chipBind.indexOf(":");
        const key = btn.dataset.chipBind.slice(0, idx);
        const rawVal = btn.dataset.chipBind.slice(idx + 1);
        f[key] = btn.dataset.chipType === "int" ? parseInt(rawVal, 10) : rawVal;
        renderModelWorkspace(modelId);
      });
    });

    scope.querySelectorAll("[data-bind]").forEach((el) => {
      const key = el.dataset.bind;
      const dtype = el.dataset.type || "str";
      const evt = el.tagName === "SELECT" || el.type === "checkbox" ? "change" : "input";
      el.addEventListener(evt, () => {
        if (dtype === "bool") f[key] = el.checked;
        else if (dtype === "int") f[key] = parseInt(el.value, 10) || 0;
        else if (dtype === "float") f[key] = parseFloat(el.value) || 0;
        else if (dtype === "opt-int") f[key] = el.value === "" ? "" : parseInt(el.value, 10);
        else f[key] = el.value;

        scope.querySelectorAll(`[data-bind="${key}"]`).forEach((peer) => {
          if (peer !== el && peer.type !== "checkbox") peer.value = f[key];
        });
        const valTag = scope.querySelector(`[data-slider-val="${key}"]`);
        if (valTag) valTag.textContent = String(f[key]);

        if (modelId === "minimax_h3" && key === "use_turbo_lora") {
          renderModelWorkspace(modelId);
          return;
        }
        if (
          (modelId === "minimax_h3" && ["width", "height", "duration_sec", "frame_length", "fps"].includes(key)) ||
          (modelId === "flux3_klein" && ["width", "height"].includes(key))
        ) {
          updateDynamicUnits(modelId);
        }
        renderCodeSnippet(modelId);
      });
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
      inp.addEventListener("input", () => { f[inp.dataset.mediaUrl].url = inp.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-media-b64]").forEach((inp) => {
      inp.addEventListener("input", () => { f[inp.dataset.mediaB64].base64 = inp.value; renderCodeSnippet(modelId); });
    });

    scope.querySelectorAll("[data-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const act = btn.dataset.action;
        if (act === "h3-len-mode") { f.lengthMode = btn.dataset.val; renderModelWorkspace(modelId); }
        else if (act === "flux-add-ref" && f.refs.length < 10) { f.refs.push({ mode: "url", url: "", base64: "", file: null, previewUrl: "" }); renderModelWorkspace(modelId); }
        else if (act === "flux-add-box") { f.layout_boxes.push({ id: `obj_${f.layout_boxes.length + 1}`, bboxStr: "200,200,800,800", desc: "" }); renderModelWorkspace(modelId); }
        else if (act === "mt-mode") { f.batchMode = btn.dataset.val === "batch"; renderModelWorkspace(modelId); }
        else if (act === "mt-add-gloss") { f.glossary.push({ k: "", v: "" }); renderModelWorkspace(modelId); }
      });
    });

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
        if (f.refs[idx]) setMediaFile(f.refs[idx], null);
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
      inp.addEventListener("input", () => { f.refs[Number(inp.dataset.refUrl)].url = inp.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-ref-b64]").forEach((inp) => {
      inp.addEventListener("input", () => { f.refs[Number(inp.dataset.refB64)].base64 = inp.value; renderCodeSnippet(modelId); });
    });
    scope.querySelectorAll("[data-box-id]").forEach((inp) => {
      inp.addEventListener("input", () => { f.layout_boxes[Number(inp.dataset.boxId)].id = inp.value; renderCodeSnippet(modelId); });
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

  function updateDynamicUnits(modelId) {
    const f = appState.forms[modelId];
    if (modelId === "minimax_h3") {
      const sz = $("h3SizeUnit");
      if (sz) sz.textContent = `${align32(f.width)} × ${align32(f.height)}`;
      const effFrames = f.lengthMode === "frames"
        ? align17k5(f.frame_length)
        : align17k5(Number(f.duration_sec || 5) * Number(f.fps || 24));
      const fp = $("h3FramePreview");
      if (fp) fp.textContent = `实际对齐：${effFrames} 帧（17k+5 网格，${f.fps} fps）`;
    } else if (modelId === "flux3_klein") {
      const sz = $("fluxSizeUnit");
      if (sz) sz.textContent = `${align16(f.width)} × ${align16(f.height)}`;
    }
  }

  /* ================= API 文档与代码生成 ================= */
  function renderApiDocs(modelId) {
    const spec = MODELS[modelId];
    $("wsReqTableBody").innerHTML = spec.reqParams
      .map(([k, t, d, c]) => `<tr><td class="mono">${esc(k)}</td><td class="mono" style="color:var(--text-muted)">${esc(t)}</td><td class="mono">${esc(d)}</td><td>${esc(c)}</td></tr>`)
      .join("");
    $("wsRespTableBody").innerHTML = spec.respParams
      .map(([k, t, desc]) => `<tr><td class="mono">${esc(k)}</td><td class="mono" style="color:var(--text-muted)">${esc(t)}</td><td>${esc(desc)}</td></tr>`)
      .join("");
    renderCodeSnippet(modelId);
  }

  function renderCodeSnippet(modelId) {
    if (!MODELS[modelId]) return;
    const { payload, files, isAsync } = buildRequestBundle(modelId, true);
    $("wsCodeSnippet").textContent = generateSnippet({
      modelId,
      origin: appState.origin,
      apiKey: appState.apiKey,
      lang: appState.codeLang,
      payload,
      files,
      isAsync,
    });
  }

  /* ================= 运行与异步轮询 ================= */
  function syncRunButtonState(modelId) {
    const btn = $("btnRunModel");
    if (!btn) return;
    const run = appState.runs[modelId];
    const running = run && (run.status === "submitting" || run.status === "queued" || run.status === "running");
    btn.disabled = Boolean(running);
  }

  function clearRunTimers(modelId) {
    const run = appState.runs[modelId];
    if (!run) return;
    if (run.timerId) clearInterval(run.timerId);
    if (run.pollId) clearInterval(run.pollId);
    run.timerId = null;
    run.pollId = null;
  }

  async function runCurrentModel() {
    const modelId = appState.route;
    if (!MODELS[modelId]) return;
    const spec = MODELS[modelId];
    const { payload, files } = buildRequestBundle(modelId, false);

    if ((modelId === "minimax_h3" || modelId === "flux3_klein") && !payload.prompt) {
      toast("请先输入提示词描述", "err");
      return;
    }
    if (["qwen3_asr", "qwen3_aligner", "bs_roformer"].includes(modelId)) {
      const media = appState.forms[modelId].audio;
      if (media.mode === "file" && !media.file) { toast("请先选择音视频文件", "err"); return; }
      if (media.mode === "url" && !media.url.trim()) { toast("请输入公网直链 URL", "err"); return; }
      if (media.mode === "base64" && !media.base64.trim()) { toast("请输入 Base64 数据", "err"); return; }
    }
    if (modelId === "qwen3_aligner" && !appState.forms.qwen3_aligner.text.trim()) {
      toast("请输入待对齐原文", "err");
      return;
    }
    if (modelId === "hy_mt3") {
      const f = appState.forms.hy_mt3;
      if (!f.batchMode && !f.text.trim()) { toast("请输入待翻译原文", "err"); return; }
      if (f.batchMode && !f.textsRaw.trim()) { toast("请输入批量原文", "err"); return; }
    }

    const realFiles = files.filter((f) => !f.placeholder && f.file);
    const useMultipart = realFiles.length > 0;

    setOutputTab("result");
    clearRunTimers(modelId);

    const runObj = {
      status: "submitting",
      startedAt: Date.now(),
      taskId: null,
      data: null,
      rawText: null,
      rawFormat: null,
      error: null,
      timerId: null,
      pollId: null,
    };
    appState.runs[modelId] = runObj;
    syncRunButtonState(modelId);
    renderResultPanel(modelId);

    runObj.timerId = setInterval(() => {
      if (appState.route === modelId) {
        const el = $("wsResultRoot").querySelector(".timer-mono");
        if (el) el.textContent = fmtDuration((Date.now() - runObj.startedAt) / 1000);
      }
    }, 500);

    try {
      let fetchOpts;
      if (useMultipart) {
        const fd = new FormData();
        realFiles.forEach((f) => fd.append(f.field, f.file, f.filename));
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

      const resp = await fetch(`${appState.origin}${spec.endpoint}`, fetchOpts);
      if (!resp.ok) throw new Error(await parseErrorResponse(resp));

      const ctype = (resp.headers.get("content-type") || "").toLowerCase();
      if (resp.status === 202) {
        const task = await resp.json();
        runObj.status = task.status || "queued";
        runObj.taskId = task.task_id;
        if (appState.route === modelId) renderResultPanel(modelId);
        startTaskPolling(modelId, task.task_id);
        refreshAllStatus();
        return;
      }

      clearRunTimers(modelId);
      runObj.status = "succeeded";
      if (ctype.includes("application/json")) runObj.data = await resp.json();
      else { runObj.rawText = await resp.text(); runObj.rawFormat = payload.response_format || "text"; }
      syncRunButtonState(modelId);
      if (appState.route === modelId) renderResultPanel(modelId);
      refreshAllStatus();
      toast(`${spec.shortName} 执行完成`, "ok");
    } catch (err) {
      clearRunTimers(modelId);
      runObj.status = "failed";
      runObj.error = err.message;
      syncRunButtonState(modelId);
      if (appState.route === modelId) renderResultPanel(modelId);
      toast("执行失败", "err");
    }
  }

  function startTaskPolling(modelId, taskId) {
    const runObj = appState.runs[modelId];
    if (!runObj) return;
    runObj.pollId = setInterval(async () => {
      try {
        const r = await fetch(`${appState.origin}/api/v1/tasks/${taskId}`, { headers: authHeaders() });
        if (!r.ok) return;
        const task = await r.json();
        runObj.status = task.status;

        if (task.status === "succeeded") {
          clearRunTimers(modelId);
          runObj.data = task.result;
          syncRunButtonState(modelId);
          if (appState.route === modelId) renderResultPanel(modelId);
          refreshAllStatus();
          toast(`${MODELS[modelId].shortName} 执行完成`, "ok");
        } else if (task.status === "failed") {
          clearRunTimers(modelId);
          runObj.error = task.error ? `[${task.error.code}] ${task.error.message}` : "任务失败";
          syncRunButtonState(modelId);
          if (appState.route === modelId) renderResultPanel(modelId);
          refreshAllStatus();
        } else if (appState.route === modelId) {
          const stBadge = $("wsResultRoot").querySelector("[data-live-status]");
          if (stBadge) stBadge.textContent = task.status;
        }
      } catch {}
    }, 2000);
  }

  /* ================= 主舞台结果渲染 ================= */
  function renderResultPanel(modelId) {
    const root = $("wsResultRoot");
    const spec = MODELS[modelId];
    const run = appState.runs[modelId];

    if (!run) {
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
          const content = spec.starters[idx][1];
          if (modelId === "hy_mt3") {
            appState.forms.hy_mt3.batchMode = false;
            appState.forms.hy_mt3.text = content;
          } else {
            appState.forms[modelId].prompt = content;
          }
          renderModelWorkspace(modelId);
        });
      });
      return;
    }

    if (run.status === "submitting" || run.status === "queued" || run.status === "running") {
      root.innerHTML = `
        <div class="empty-stage">
          <div class="empty-logo-ring">
            <img class="vendor-logo xl" src="${esc(spec.logo)}" alt="" />
          </div>
          <div class="gemini-loader-bar"></div>
          <div class="timer-mono">${fmtDuration((Date.now() - run.startedAt) / 1000)}</div>
          <div class="row-inline">
            <span class="badge warn" data-live-status>${esc(run.status)}</span>
            ${run.taskId ? `<span class="badge mono">${esc(run.taskId)}</span>` : ""}
          </div>
          <div class="empty-desc">正在云端 GPU 推理中，首次冷启动加载模型耗时略长，热驻留后秒级响应。</div>
        </div>
      `;
      return;
    }

    if (run.status === "failed") {
      root.innerHTML = `
        <div class="result-surface">
          <div class="result-bar">
            <span class="badge err">执行失败</span>
            ${run.taskId ? `<span class="meta-chip">${esc(run.taskId)}</span>` : ""}
          </div>
          <div class="err-banner">${esc(run.error)}</div>
        </div>
      `;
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
    } else if (modelId === "hy_mt3") {
      const list = d.translations || [];
      const body = list.length <= 1
        ? `<div class="text-result-box">${esc(d.translated_text ?? list[0] ?? "")}</div>`
        : `<div class="doc-card"><div class="table-scroll"><table class="data-table"><thead><tr><th style="width:56px">#</th><th>译文</th></tr></thead><tbody>${list.map((t, i) => `<tr><td class="mono">${i + 1}</td><td>${esc(t)}</td></tr>`).join("")}</tbody></table></div></div>`;
      html = `
        <div class="result-bar">
          <div class="row-inline">
            <span class="badge ok">已完成</span>
            <span class="meta-chip">${esc(d.target_lang)}</span>
            <span class="meta-chip">${d.count} 条</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
          <button type="button" class="btn sm primary" id="btnCopyMt">复制译文</button>
        </div>
        ${body}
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

    root.innerHTML = `<div class="result-surface">${html}<details class="adv-group"><summary><span>完整响应 JSON</span>${chevronSvg()}</summary><pre class="code-pre" style="max-height:260px">${esc(JSON.stringify(d, null, 2))}</pre></details></div>`;

    root.querySelectorAll("[data-pipe-h3]").forEach((btn) => {
      btn.addEventListener("click", () => {
        appState.forms.minimax_h3.first_frame = { mode: "url", url: btn.dataset.pipeH3, base64: "", file: null, previewUrl: "" };
        navigate("minimax_h3");
        toast("已填入 MiniMax-H3 首帧", "ok");
      });
    });
    if ($("btnCopyMt")) $("btnCopyMt").addEventListener("click", () => copyText((d.translations || []).join("\n")));
    if ($("btnCopyAsr")) $("btnCopyAsr").addEventListener("click", () => copyText(d.text || ""));
    if ($("btnAsrToMt")) $("btnAsrToMt").addEventListener("click", () => { appState.forms.hy_mt3.batchMode = false; appState.forms.hy_mt3.text = d.text || ""; navigate("hy_mt3"); });
    if ($("btnAsrToAlign")) $("btnAsrToAlign").addEventListener("click", () => { appState.forms.qwen3_aligner.text = d.text || ""; navigate("qwen3_aligner"); });
    if ($("btnDlSrt")) $("btnDlSrt").addEventListener("click", () => downloadTextFile("qwen3_asr.srt", d.srt));
    if ($("btnDlVtt")) $("btnDlVtt").addEventListener("click", () => downloadTextFile("qwen3_asr.vtt", d.vtt));
    if ($("btnAlSrt")) $("btnAlSrt").addEventListener("click", () => downloadTextFile("alignment.srt", d.srt || ""));
    if ($("btnAlVtt")) $("btnAlVtt").addEventListener("click", () => downloadTextFile("alignment.vtt", d.vtt || ""));
    if ($("btnAlJson")) $("btnAlJson").addEventListener("click", () => downloadTextFile("alignment.json", JSON.stringify(d, null, 2)));
  }

  /* ================= 任务队列 ================= */
  async function refreshTasks() {
    try {
      const qs = new URLSearchParams({ limit: "100" });
      if (appState.taskFilter) qs.set("status", appState.taskFilter);
      const r = await fetch(`${appState.origin}/api/v1/tasks?${qs.toString()}`, { headers: authHeaders() });
      if (!r.ok) throw new Error(await parseErrorResponse(r));
      const data = await r.json();
      appState.tasksList = data.tasks || [];
      renderTasksTable();
    } catch (err) {
      $("tasksTableBody").innerHTML = `<tr><td colspan="7" class="mono">${esc(err.message)}</td></tr>`;
    }
  }

  function renderTasksTable() {
    const tbody = $("tasksTableBody");
    if (!appState.tasksList.length) {
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:42px">暂无任务记录</td></tr>`;
      return;
    }

    tbody.innerHTML = appState.tasksList.map((t) => {
      const badgeCls = t.status === "succeeded" ? "ok" : t.status === "failed" ? "err" : "warn";
      const spec = MODELS[t.model];
      const modelCell = spec
        ? `<div class="row-inline"><img class="vendor-logo" style="width:18px;height:18px" src="${esc(spec.logo)}" alt="" /><span>${esc(spec.shortName)}</span></div>`
        : esc(t.model);
      const summary = Object.entries(t.params_summary || {}).slice(0, 3).map(([k, v]) => `${k}=${v}`).join(" · ");
      const canDel = t.status === "succeeded" || t.status === "failed";
      return `
        <tr>
          <td class="mono">${esc(t.task_id)}</td>
          <td>${modelCell}</td>
          <td><span class="badge ${badgeCls}">${esc(t.status)}</span></td>
          <td class="mono" style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(summary)}</td>
          <td class="mono">${t.elapsed_sec != null ? `${t.elapsed_sec}s` : "--"}</td>
          <td class="mono">${fmtTime(t.created_at)}</td>
          <td>
            <div class="row-inline">
              ${t.status === "succeeded" ? `<button type="button" class="btn sm tonal" data-view-task="${esc(t.task_id)}">查看</button>` : ""}
              ${canDel ? `<button type="button" class="btn sm danger-ghost" data-del-task="${esc(t.task_id)}">删除</button>` : ""}
            </div>
          </td>
        </tr>
      `;
    }).join("");

    tbody.querySelectorAll("[data-view-task]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const task = appState.tasksList.find((x) => x.task_id === btn.dataset.viewTask);
        if (!task || !MODELS[task.model]) return;
        appState.runs[task.model] = { status: "succeeded", startedAt: Date.now(), taskId: task.task_id, data: task.result, rawText: null, rawFormat: null, error: null };
        setOutputTab("result");
        navigate(task.model);
      });
    });

    tbody.querySelectorAll("[data-del-task]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const r = await fetch(`${appState.origin}/api/v1/tasks/${btn.dataset.delTask}`, { method: "DELETE", headers: authHeaders() });
          if (!r.ok) throw new Error(await parseErrorResponse(r));
          toast("已删除任务", "ok");
          refreshTasks();
          refreshAllStatus();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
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
      try { localStorage.setItem(STORAGE_KEY, appState.apiKey); } catch {}
      if (MODELS[appState.route]) renderCodeSnippet(appState.route);
    });

    $("btnToggleKey").addEventListener("click", () => {
      const el = $("apiKeyInput");
      el.type = el.type === "password" ? "text" : "password";
    });

    $("btnUnloadOverview").addEventListener("click", () => unloadVram(null));
    $("btnRefreshOverview").addEventListener("click", () => refreshAllStatus(true));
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

    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && MODELS[appState.route]) {
        e.preventDefault();
        runCurrentModel();
      }
    });
  }

  initAuth();
  renderSidebarModels();
  bindGlobalEvents();
  refreshAllStatus();
  setInterval(() => {
    refreshAllStatus(false);
    if (appState.route === "tasks") refreshTasks();
  }, 15000);
})();

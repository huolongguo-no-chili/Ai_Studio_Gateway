/* AI Studio Gateway 控制台核心交互逻辑 */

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
        prompt: "A cinematic tracking shot of a silver sports car speeding through a neon rain-soaked street at night. Audio: deep engine roar, rain, distant thunder.",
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
        first_frame: { mode: "url", url: "", base64: "", file: null },
        last_frame: { mode: "url", url: "", base64: "", file: null },
      },
      flux3_klein: {
        prompt: "Editorial portrait of a detective under a translucent umbrella on a rain-slicked neon alley at night, 85mm lens, crisp natural texture.",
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
        text: "All six multimodal models are deployed behind a unified GPU gateway with dynamic VRAM scheduling.",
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
      : "http://127.0.0.1:8000",
    apiKey: "",
    route: "overview", // overview | tasks | <model_id>
    outTab: "result", // result | api
    codeLang: "curl", // curl | python | typescript
    taskFilter: "",
    health: null,
    modelsMeta: {},
    tasksList: [],
    forms: defaultFormState(),
    runs: {}, // modelId -> { status, startedAt, taskId, data, rawText, rawFormat, error, timerId, pollId }
  };

  const $ = (id) => document.getElementById(id);

  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function toast(msg, kind = "") {
    const box = $("toastContainer");
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    box.appendChild(el);
    setTimeout(() => {
      if (el.parentNode) el.parentNode.removeChild(el);
    }, 3000);
  }

  async function copyText(str) {
    try {
      await navigator.clipboard.writeText(str);
      toast("已复制", "ok");
    } catch {
      const ta = document.createElement("textarea");
      ta.value = str;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
      toast("已复制", "ok");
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
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  }

  function fmtTime(ts) {
    if (!ts) return "--";
    const d = new Date(ts * 1000);
    return d.toLocaleTimeString([], { hour12: false });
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

  /* ================= 鉴权初始化 ================= */
  function initAuth() {
    const params = new URLSearchParams(window.location.search);
    const urlKey = params.get("key");
    if (urlKey) {
      appState.apiKey = urlKey.trim();
      try { localStorage.setItem(STORAGE_KEY, appState.apiKey); } catch {}
      if (window.history && window.history.replaceState) {
        const cleanUrl = window.location.pathname + window.location.hash;
        window.history.replaceState({}, document.title, cleanUrl);
      }
    } else {
      try {
        appState.apiKey = localStorage.getItem(STORAGE_KEY) || "sk-studio-8888";
      } catch {
        appState.apiKey = "sk-studio-8888";
      }
    }
    $("apiKeyInput").value = appState.apiKey;
    $("sidebarOrigin").textContent = appState.origin;
  }

  /* ================= 侧边栏与路由 ================= */
  function renderSidebarModels() {
    const container = $("sidebarModels");
    container.innerHTML = MODEL_ORDER.map((id) => {
      const spec = MODELS[id];
      const meta = appState.modelsMeta[id];
      let dotClass = "";
      if (meta) {
        dotClass = meta.resident ? "ok" : meta.disk_ready ? "" : "err";
      }
      const activeClass = appState.route === id ? "active" : "";
      return `
        <button type="button" class="nav-item ${activeClass}" data-route="${id}">
          <span class="nav-item-left">
            <span class="dot ${dotClass}"></span>
            <span class="nav-item-title">${esc(spec.shortName)}</span>
          </span>
          <span class="nav-meta">
            <span class="nav-tag">${esc(spec.tag)}</span>
          </span>
        </button>
      `;
    }).join("");

    container.querySelectorAll("[data-route]").forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.dataset.route));
    });
  }

  function navigate(route) {
    appState.route = route;
    $("sidebar").classList.remove("open");

    document.querySelectorAll(".sidebar .nav-item[data-route]").forEach((el) => {
      el.classList.toggle("active", el.dataset.route === route);
    });

    $("view-overview").classList.toggle("hidden", route !== "overview");
    $("view-tasks").classList.toggle("hidden", route !== "tasks");
    $("view-model").classList.toggle("hidden", route === "overview" || route === "tasks");

    if (route === "overview") {
      refreshAllStatus();
    } else if (route === "tasks") {
      refreshTasks();
    } else if (MODELS[route]) {
      renderModelWorkspace(route);
    }
  }

  /* ================= 健康与模型状态轮询 ================= */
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

      updateHeaderTelemetry(health, latency);
      renderSidebarModels();
      renderOverview(health, latency);
      if (MODELS[appState.route]) updateWorkspaceStatusBadge(appState.route);
      if (showToast) toast("状态已刷新", "ok");
    } catch (err) {
      $("healthDot").className = "dot err";
      $("topGpuName").textContent = "离线";
      if (showToast) toast(`连接失败: ${err.message}`, "err");
    }
  }

  function updateHeaderTelemetry(h, latency) {
    $("appVersion").textContent = `v${h.version || "3.0"}`;
    $("healthDot").className = h.busy ? "dot warn" : "dot ok";
    $("topGpuName").textContent = h.gpu_name || "GPU";
    const total = Number(h.vram_total_gb || 0);
    const used = Number(h.vram_used_gb || 0);
    $("topVramNums").textContent = total > 0 ? `${used.toFixed(1)} / ${total.toFixed(1)} GB` : "CPU";
    $("topVramFill").style.width = `${Math.min(100, Math.max(0, Number(h.vram_utilization_pct || 0)))}%`;

    const resName = h.resident_model && MODELS[h.resident_model]
      ? MODELS[h.resident_model].shortName
      : "空闲";
    $("topResident").textContent = resName;

    const activeCount = (h.queue_length || 0) + (h.running_tasks || 0);
    const badge = $("navTaskBadge");
    badge.textContent = String(activeCount);
    badge.classList.toggle("active", activeCount > 0);
  }

  function renderOverview(h, latency) {
    $("ovGpu").textContent = h.gpu_name || "--";
    $("ovLatency").textContent = `${latency} ms`;
    const total = Number(h.vram_total_gb || 0);
    const used = Number(h.vram_used_gb || 0);
    $("ovVram").textContent = total > 0 ? `${used.toFixed(2)} / ${total.toFixed(2)} GB` : "N/A";
    $("ovVramPct").textContent = total > 0 ? `${Number(h.vram_utilization_pct || 0).toFixed(1)}%` : "CPU Mode";
    $("ovResident").textContent = h.resident_model && MODELS[h.resident_model]
      ? MODELS[h.resident_model].shortName
      : "空闲";
    $("ovBusy").textContent = h.busy ? `running: ${h.active_model || ""}` : "idle";
    $("ovQueue").textContent = String((h.queue_length || 0) + (h.running_tasks || 0));
    $("ovRunning").textContent = `queued ${h.queue_length || 0} · running ${h.running_tasks || 0}`;

    const grid = $("overviewModelsGrid");
    grid.innerHTML = MODEL_ORDER.map((id) => {
      const spec = MODELS[id];
      const meta = appState.modelsMeta[id] || {};
      const diskBadge = meta.disk_ready
        ? `<span class="badge green">已落盘</span>`
        : `<span class="badge red">未落盘</span>`;
      const resBadge = meta.resident
        ? `<span class="badge dark">驻留显存</span>`
        : `<span class="badge">${spec.tag}</span>`;
      const vramBtn = meta.resident
        ? `<button type="button" class="btn sm" data-unload-model="${id}">卸载</button>`
        : `<button type="button" class="btn sm" data-preload-model="${id}" ${meta.disk_ready ? "" : "disabled"}>预热</button>`;

      return `
        <div class="model-card">
          <div>
            <div class="model-card-top">
              <div>
                <div class="model-card-name">${esc(spec.shortName)}</div>
                <div class="model-card-repo">${esc(spec.repo)}</div>
              </div>
              <div class="badges-row">${resBadge}</div>
            </div>
          </div>
          <div class="model-card-endpoint">POST ${esc(spec.endpoint)}</div>
          <div class="model-card-actions">
            <div class="badges-row">${diskBadge}</div>
            <div class="badges-row">
              ${vramBtn}
              <button type="button" class="btn sm primary" data-open-model="${id}">打开</button>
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
      toast("显存已释放", "ok");
      await refreshAllStatus();
    } catch (err) {
      toast(err.message, "err");
    }
  }

  async function preloadModel(modelId, btn) {
    if (btn) btn.disabled = true;
    toast(`正在预热 ${MODELS[modelId].shortName}`);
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

  /* ================= 通用表单构建小部件 ================= */
  function renderMediaWidget(label, prefix, mediaObj, accept) {
    const modes = [
      ["file", "文件"],
      ["url", "URL"],
      ["base64", "Base64"],
    ];
    const seg = modes
      .map(
        ([m, t]) =>
          `<button type="button" class="seg-btn ${mediaObj.mode === m ? "active" : ""}" data-media-mode="${prefix}:${m}">${t}</button>`
      )
      .join("");

    let body = "";
    if (mediaObj.mode === "file") {
      const nameTag = mediaObj.file ? `<span class="mono">${esc(mediaObj.file.name)}</span>` : "";
      body = `
        <div class="file-drop">
          <input type="file" accept="${accept}" data-media-file="${prefix}" />
        </div>
        ${nameTag}
      `;
    } else if (mediaObj.mode === "url") {
      body = `<input class="input mono" type="url" placeholder="https://..." value="${esc(mediaObj.url)}" data-media-url="${prefix}" />`;
    } else {
      body = `<textarea class="textarea mono" rows="2" placeholder="data:...;base64,..." data-media-b64="${prefix}">${esc(mediaObj.base64)}</textarea>`;
    }

    return `
      <div class="field">
        <div class="field-head">
          <span class="field-label">${esc(label)}</span>
          <div class="segmented">${seg}</div>
        </div>
        <div class="media-input-box">${body}</div>
      </div>
    `;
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

  function align32(v) {
    return Math.max(256, Math.floor(Number(v || 256) / 32) * 32);
  }

  function align16(v) {
    return Math.max(256, Math.floor(Number(v || 256) / 16) * 16);
  }

  function align17k5(frames) {
    const raw = Math.max(5, Math.round(frames));
    const rem = (raw - 5) % 17;
    return rem === 0 ? raw : raw + (17 - rem);
  }

  function chevronSvg() {
    return `<svg class="advanced-chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="6 9 12 15 18 9"/></svg>`;
  }

  /* ================= 6 个独立模型表单渲染 ================= */
  function buildFormHtml(modelId) {
    const f = appState.forms[modelId];

    if (modelId === "minimax_h3") {
      const effFrames = f.lengthMode === "frames"
        ? align17k5(f.frame_length)
        : align17k5(Number(f.duration_sec || 5) * Number(f.fps || 24));
      return `
        <div class="field">
          <div class="field-head"><span class="field-label">Prompt</span></div>
          <textarea class="textarea" rows="4" data-bind="prompt">${esc(f.prompt)}</textarea>
        </div>

        <div class="grid-2">
          <div class="field">
            <div class="field-head">
              <span class="field-label">宽度</span>
              <span class="field-unit">${align32(f.width)} px</span>
            </div>
            <input class="input mono" type="number" min="256" max="1920" step="32" value="${f.width}" data-bind="width" data-type="int" />
          </div>
          <div class="field">
            <div class="field-head">
              <span class="field-label">高度</span>
              <span class="field-unit">${align32(f.height)} px</span>
            </div>
            <input class="input mono" type="number" min="256" max="1920" step="32" value="${f.height}" data-bind="height" data-type="int" />
          </div>
        </div>

        <div class="field">
          <div class="field-head">
            <span class="field-label">时长 / 帧数</span>
            <div class="segmented">
              <button type="button" class="seg-btn ${f.lengthMode === "duration" ? "active" : ""}" data-action="h3-len-mode" data-val="duration">秒数</button>
              <button type="button" class="seg-btn ${f.lengthMode === "frames" ? "active" : ""}" data-action="h3-len-mode" data-val="frames">帧数</button>
            </div>
          </div>
          ${
            f.lengthMode === "duration"
              ? `<div class="grid-2">
                  <input class="input mono" type="number" min="0.5" max="30" step="0.5" value="${f.duration_sec}" data-bind="duration_sec" data-type="float" />
                  <div class="input mono" style="background:#f4f4f5;color:#62626a">${effFrames} f</div>
                 </div>`
              : `<div class="grid-2">
                  <input class="input mono" type="number" min="5" max="720" step="17" value="${f.frame_length}" data-bind="frame_length" data-type="int" />
                  <div class="input mono" style="background:#f4f4f5;color:#62626a">${effFrames} f</div>
                 </div>`
          }
        </div>

        <label class="switch-row">
          <span class="field-label">Turbo LoRA</span>
          <input type="checkbox" ${f.use_turbo_lora ? "checked" : ""} data-bind="use_turbo_lora" data-type="bool" />
        </label>

        ${renderMediaWidget("首帧 first_frame", "first_frame", f.first_frame, "image/*")}

        <details class="advanced-box">
          <summary><span>高级参数</span>${chevronSvg()}</summary>
          <div class="advanced-body">
            ${renderMediaWidget("尾帧 last_frame", "last_frame", f.last_frame, "image/*")}
            <div class="grid-2">
              <div class="field">
                <div class="field-head"><span class="field-label">帧率</span><span class="field-unit">fps</span></div>
                <input class="input mono" type="number" min="8" max="60" step="1" value="${f.fps}" data-bind="fps" data-type="float" />
              </div>
              <div class="field">
                <div class="field-head"><span class="field-label">步数 steps</span><span class="field-unit">${f.steps === "" ? (f.use_turbo_lora ? "auto 4" : "auto 20") : f.steps}</span></div>
                <input class="input mono" type="number" min="1" max="100" placeholder="auto" value="${esc(f.steps)}" data-bind="steps" data-type="opt-int" />
              </div>
            </div>
            <div class="grid-2">
              <div class="field">
                <div class="field-head"><span class="field-label">LoRA 强度</span><span class="field-unit">0~1.5</span></div>
                <input class="input mono" type="number" min="0" max="1.5" step="0.05" value="${f.lora_strength}" data-bind="lora_strength" data-type="float" />
              </div>
              <div class="field">
                <div class="field-head"><span class="field-label">Denoise</span><span class="field-unit">0.05~1</span></div>
                <input class="input mono" type="number" min="0.05" max="1" step="0.05" value="${f.denoise}" data-bind="denoise" data-type="float" />
              </div>
            </div>
            <div class="grid-2">
              <div class="field">
                <span class="field-label">采样器 sampler_name</span>
                <select class="select mono" data-bind="sampler_name">${renderSelectOptions(MINIMAX_SAMPLERS, f.sampler_name)}</select>
              </div>
              <div class="field">
                <span class="field-label">调度器 scheduler</span>
                <select class="select mono" data-bind="scheduler">${renderSelectOptions(MINIMAX_SCHEDULERS, f.scheduler)}</select>
              </div>
            </div>
            <div class="grid-2">
              <div class="field">
                <span class="field-label">Seed</span>
                <input class="input mono" type="number" min="0" placeholder="random" value="${esc(f.seed)}" data-bind="seed" data-type="opt-int" />
              </div>
              <div class="field">
                <span class="field-label">输出格式</span>
                <select class="select mono" data-bind="output_format">${renderSelectOptions(["mp4", "webm"], f.output_format)}</select>
              </div>
            </div>
            <label class="switch-row">
              <span class="field-label">原生双声道音频 enable_audio</span>
              <input type="checkbox" ${f.enable_audio ? "checked" : ""} data-bind="enable_audio" data-type="bool" />
            </label>
          </div>
        </details>
      `;
    }

    if (modelId === "flux3_klein") {
      const refsHtml = f.refs.map((ref, idx) => `
        <div class="ref-item">
          <div class="ref-item-head">
            <span>&lt;ref_image_${idx}&gt;</span>
            <div class="badges-row">
              <div class="segmented">
                <button type="button" class="seg-btn ${ref.mode === "url" ? "active" : ""}" data-ref-mode="${idx}:url">URL</button>
                <button type="button" class="seg-btn ${ref.mode === "file" ? "active" : ""}" data-ref-mode="${idx}:file">文件</button>
                <button type="button" class="seg-btn ${ref.mode === "base64" ? "active" : ""}" data-ref-mode="${idx}:base64">B64</button>
              </div>
              <button type="button" class="icon-btn danger" data-ref-del="${idx}" title="移除">×</button>
            </div>
          </div>
          ${
            ref.mode === "file"
              ? `<div class="file-drop"><input type="file" accept="image/*" data-ref-file="${idx}" /></div>${ref.file ? `<span class="mono" style="font-size:11px">${esc(ref.file.name)}</span>` : ""}`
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
          <input class="input bbox-desc" placeholder="desc" value="${esc(box.desc)}" data-box-desc="${idx}" />
        </div>
      `).join("");

      return `
        <div class="field">
          <div class="field-head"><span class="field-label">Prompt</span></div>
          <textarea class="textarea" rows="4" data-bind="prompt">${esc(f.prompt)}</textarea>
        </div>

        <div class="grid-2">
          <div class="field">
            <div class="field-head"><span class="field-label">宽度</span><span class="field-unit">${align16(f.width)} px</span></div>
            <input class="input mono" type="number" min="256" max="2048" step="16" value="${f.width}" data-bind="width" data-type="int" />
          </div>
          <div class="field">
            <div class="field-head"><span class="field-label">高度</span><span class="field-unit">${align16(f.height)} px</span></div>
            <input class="input mono" type="number" min="256" max="2048" step="16" value="${f.height}" data-bind="height" data-type="int" />
          </div>
        </div>

        <div class="grid-3">
          <div class="field">
            <span class="field-label">步数</span>
            <input class="input mono" type="number" min="1" max="50" value="${f.num_inference_steps}" data-bind="num_inference_steps" data-type="int" />
          </div>
          <div class="field">
            <span class="field-label">数量</span>
            <input class="input mono" type="number" min="1" max="4" value="${f.num_images}" data-bind="num_images" data-type="int" />
          </div>
          <div class="field">
            <span class="field-label">格式</span>
            <select class="select mono" data-bind="output_format">${renderSelectOptions(["png", "webp", "jpeg"], f.output_format)}</select>
          </div>
        </div>

        <div class="field">
          <div class="field-head">
            <span class="field-label">参考图 (${f.refs.length}/10)</span>
            <button type="button" class="btn sm" data-action="flux-add-ref" ${f.refs.length >= 10 ? "disabled" : ""}>+ 添加</button>
          </div>
          <div class="list-stack">${refsHtml}</div>
        </div>

        <details class="advanced-box">
          <summary><span>高级参数</span>${chevronSvg()}</summary>
          <div class="advanced-body">
            <div class="grid-2">
              <div class="field">
                <span class="field-label">Seed</span>
                <input class="input mono" type="number" min="0" placeholder="random" value="${esc(f.seed)}" data-bind="seed" data-type="opt-int" />
              </div>
              <div class="field">
                <div class="field-head"><span class="field-label">质量 quality</span><span class="field-unit">1~100</span></div>
                <input class="input mono" type="number" min="1" max="100" value="${f.output_quality}" data-bind="output_quality" data-type="int" />
              </div>
            </div>
            <label class="switch-row">
              <span class="field-label">同步模式 sync</span>
              <input type="checkbox" ${f.sync ? "checked" : ""} data-bind="sync" data-type="bool" />
            </label>
            <div class="field">
              <div class="field-head">
                <span class="field-label">Layout Boxes</span>
                <button type="button" class="btn sm" data-action="flux-add-box">+ 区域</button>
              </div>
              <div class="list-stack">${boxesHtml}</div>
            </div>
          </div>
        </details>
      `;
    }

    if (modelId === "hy_mt3") {
      const glossaryHtml = f.glossary.map((item, idx) => `
        <div class="kv-row">
          <input class="input mono" placeholder="Source" value="${esc(item.k)}" data-gloss-k="${idx}" />
          <input class="input mono" placeholder="Target" value="${esc(item.v)}" data-gloss-v="${idx}" />
          <button type="button" class="icon-btn danger" data-gloss-del="${idx}">×</button>
        </div>
      `).join("");

      return `
        <div class="field">
          <div class="field-head">
            <span class="field-label">输入模式</span>
            <div class="segmented">
              <button type="button" class="seg-btn ${!f.batchMode ? "active" : ""}" data-action="mt-mode" data-val="single">单条</button>
              <button type="button" class="seg-btn ${f.batchMode ? "active" : ""}" data-action="mt-mode" data-val="batch">批量</button>
            </div>
          </div>
          ${
            !f.batchMode
              ? `<textarea class="textarea" rows="6" data-bind="text">${esc(f.text)}</textarea>`
              : `<textarea class="textarea" rows="6" placeholder="每行一条文本" data-bind="textsRaw">${esc(f.textsRaw)}</textarea>`
          }
        </div>

        <div class="grid-2">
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

        <div class="field">
          <div class="field-head">
            <span class="field-label">术语表 glossary</span>
            <button type="button" class="btn sm" data-action="mt-add-gloss">+ 词条</button>
          </div>
          <div class="list-stack">${glossaryHtml}</div>
        </div>

        <details class="advanced-box">
          <summary><span>高级参数</span>${chevronSvg()}</summary>
          <div class="advanced-body">
            <div class="field">
              <span class="field-label">上下文 context</span>
              <textarea class="textarea" rows="2" data-bind="context">${esc(f.context)}</textarea>
            </div>
            <div class="grid-2">
              <div class="field">
                <div class="field-head"><span class="field-label">Temperature</span><span class="field-unit">0~2</span></div>
                <input class="input mono" type="number" min="0" max="2" step="0.05" value="${f.temperature}" data-bind="temperature" data-type="float" />
              </div>
              <div class="field">
                <div class="field-head"><span class="field-label">Top P</span><span class="field-unit">0.01~1</span></div>
                <input class="input mono" type="number" min="0.01" max="1" step="0.05" value="${f.top_p}" data-bind="top_p" data-type="float" />
              </div>
            </div>
            <div class="grid-3">
              <div class="field">
                <span class="field-label">Top K</span>
                <input class="input mono" type="number" min="0" max="100" value="${f.top_k}" data-bind="top_k" data-type="int" />
              </div>
              <div class="field">
                <span class="field-label">重复惩罚</span>
                <input class="input mono" type="number" min="1" max="2" step="0.05" value="${f.repetition_penalty}" data-bind="repetition_penalty" data-type="float" />
              </div>
              <div class="field">
                <span class="field-label">Max Tokens</span>
                <input class="input mono" type="number" min="16" max="8192" step="64" value="${f.max_new_tokens}" data-bind="max_new_tokens" data-type="int" />
              </div>
            </div>
            <label class="switch-row">
              <span class="field-label">同步模式 sync</span>
              <input type="checkbox" ${f.sync ? "checked" : ""} data-bind="sync" data-type="bool" />
            </label>
          </div>
        </details>
      `;
    }

    if (modelId === "qwen3_asr") {
      return `
        ${renderMediaWidget("音频输入", "audio", f.audio, "audio/*,video/*")}

        <div class="grid-2">
          <div class="field">
            <span class="field-label">语言 / 方言</span>
            <select class="select" data-bind="language">
              <option value="auto" ${f.language === "auto" ? "selected" : ""}>auto</option>
              <optgroup label="30 核心语言">
                ${renderSelectOptions(QWEN3_ASR_CORE_LANGS, f.language)}
              </optgroup>
              <optgroup label="22 中文方言">
                ${renderSelectOptions(QWEN3_ASR_DIALECTS, f.language)}
              </optgroup>
            </select>
          </div>
          <div class="field">
            <span class="field-label">返回格式</span>
            <select class="select mono" data-bind="response_format">${renderSelectOptions(["json", "text", "srt", "vtt"], f.response_format)}</select>
          </div>
        </div>

        <label class="switch-row">
          <span class="field-label">时间戳对齐 with_timestamps</span>
          <input type="checkbox" ${f.with_timestamps ? "checked" : ""} data-bind="with_timestamps" data-type="bool" />
        </label>

        <details class="advanced-box">
          <summary><span>高级参数</span>${chevronSvg()}</summary>
          <div class="advanced-body">
            <div class="grid-2">
              <div class="field">
                <span class="field-label">max_new_tokens</span>
                <input class="input mono" type="number" min="64" max="8192" step="64" value="${f.max_new_tokens}" data-bind="max_new_tokens" data-type="int" />
              </div>
              <div class="field">
                <span class="field-label">batch_size</span>
                <input class="input mono" type="number" min="1" max="128" value="${f.max_inference_batch_size}" data-bind="max_inference_batch_size" data-type="int" />
              </div>
            </div>
            <label class="switch-row">
              <span class="field-label">同步模式 sync</span>
              <input type="checkbox" ${f.sync ? "checked" : ""} data-bind="sync" data-type="bool" />
            </label>
          </div>
        </details>
      `;
    }

    if (modelId === "qwen3_aligner") {
      return `
        ${renderMediaWidget("音频输入", "audio", f.audio, "audio/*,video/*")}

        <div class="field">
          <span class="field-label">待对齐原文</span>
          <textarea class="textarea" rows="5" placeholder="输入台词或歌词原文" data-bind="text">${esc(f.text)}</textarea>
        </div>

        <div class="grid-3">
          <div class="field">
            <span class="field-label">对齐语言</span>
            <select class="select" data-bind="language">${renderSelectOptions(QWEN3_ALIGNER_LANGS, f.language)}</select>
          </div>
          <div class="field">
            <span class="field-label">粒度</span>
            <select class="select mono" data-bind="granularity">${renderSelectOptions(["word", "char"], f.granularity)}</select>
          </div>
          <div class="field">
            <span class="field-label">返回格式</span>
            <select class="select mono" data-bind="response_format">${renderSelectOptions(["json", "srt", "vtt"], f.response_format)}</select>
          </div>
        </div>

        <details class="advanced-box">
          <summary><span>高级参数</span>${chevronSvg()}</summary>
          <div class="advanced-body">
            <label class="switch-row">
              <span class="field-label">同步模式 sync</span>
              <input type="checkbox" ${f.sync ? "checked" : ""} data-bind="sync" data-type="bool" />
            </label>
          </div>
        </details>
      `;
    }

    // bs_roformer
    return `
      ${renderMediaWidget("音视频输入", "audio", f.audio, "audio/*,video/*")}

      <div class="grid-2">
        <div class="field">
          <span class="field-label">输出格式</span>
          <select class="select mono" data-bind="output_format">${renderSelectOptions(["wav", "flac", "mp3", "m4a"], f.output_format)}</select>
        </div>
        <div class="field">
          <span class="field-label">导出音轨</span>
          <select class="select" data-bind="output_single_stem">
            <option value="" ${f.output_single_stem === "" ? "selected" : ""}>双轨全出</option>
            <option value="Vocals" ${f.output_single_stem === "Vocals" ? "selected" : ""}>Vocals</option>
            <option value="Instrumental" ${f.output_single_stem === "Instrumental" ? "selected" : ""}>Instrumental</option>
          </select>
        </div>
      </div>

      <label class="switch-row">
        <span class="field-label">同步模式 sync</span>
        <input type="checkbox" ${f.sync ? "checked" : ""} data-bind="sync" data-type="bool" />
      </label>

      <details class="advanced-box">
        <summary><span>高级参数</span>${chevronSvg()}</summary>
        <div class="advanced-body">
          <div class="grid-2">
            <div class="field">
              <div class="field-head"><span class="field-label">采样率</span><span class="field-unit">Hz</span></div>
              <input class="input mono" type="number" min="8000" max="192000" step="100" value="${f.sample_rate}" data-bind="sample_rate" data-type="int" />
            </div>
            <div class="field">
              <span class="field-label">比特率</span>
              <select class="select mono" data-bind="bitrate">${renderSelectOptions(["128k", "192k", "256k", "320k"], f.bitrate)}</select>
            </div>
          </div>
          <div class="grid-2">
            <div class="field">
              <div class="field-head"><span class="field-label">归一化阈值</span><span class="field-unit">0.1~1</span></div>
              <input class="input mono" type="number" min="0.1" max="1" step="0.05" value="${f.normalization_threshold}" data-bind="normalization_threshold" data-type="float" />
            </div>
            <div class="field">
              <div class="field-head"><span class="field-label">增益阈值</span><span class="field-unit">0~1</span></div>
              <input class="input mono" type="number" min="0" max="1" step="0.05" value="${f.amplification_threshold}" data-bind="amplification_threshold" data-type="float" />
            </div>
          </div>
          <label class="switch-row">
            <span class="field-label">频谱反相 invert_using_spec</span>
            <input type="checkbox" ${f.invert_using_spec ? "checked" : ""} data-bind="invert_using_spec" data-type="bool" />
          </label>
          <div class="grid-2">
            <div class="field">
              <span class="field-label">segment_size</span>
              <input class="input mono" type="number" min="32" max="1024" step="32" value="${f.segment_size}" data-bind="segment_size" data-type="int" />
            </div>
            <div class="field">
              <span class="field-label">overlap</span>
              <input class="input mono" type="number" min="2" max="50" value="${f.overlap}" data-bind="overlap" data-type="int" />
            </div>
          </div>
          <div class="grid-2">
            <div class="field">
              <span class="field-label">batch_size</span>
              <input class="input mono" type="number" min="1" max="16" value="${f.batch_size}" data-bind="batch_size" data-type="int" />
            </div>
            <div class="field">
              <div class="field-head"><span class="field-label">pitch_shift</span><span class="field-unit">st</span></div>
              <input class="input mono" type="number" min="-12" max="12" value="${f.pitch_shift}" data-bind="pitch_shift" data-type="int" />
            </div>
          </div>
          <label class="switch-row">
            <span class="field-label">override_model_segment_size</span>
            <input type="checkbox" ${f.override_model_segment_size ? "checked" : ""} data-bind="override_model_segment_size" data-type="bool" />
          </label>
        </div>
      </details>
    `;
  }

  /* ================= 组装当前模型的实际请求 Payload 与文件 ================= */
  function buildRequestBundle(modelId) {
    const f = appState.forms[modelId];
    const payload = {};
    const files = [];
    let isAsync = false;

    if (modelId === "minimax_h3") {
      isAsync = true;
      payload.prompt = f.prompt.trim();
      payload.width = align32(f.width);
      payload.height = align32(f.height);
      if (f.lengthMode === "frames") {
        payload.frame_length = align17k5(f.frame_length);
      } else {
        payload.duration_sec = Number(f.duration_sec);
      }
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
      payload.prompt = f.prompt.trim();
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
        if (ref.mode === "file" && ref.file) {
          files.push({ field: "reference_files", file: ref.file, filename: ref.file.name });
        } else if (ref.mode === "url" && ref.url.trim()) {
          refStrs.push(ref.url.trim());
        } else if (ref.mode === "base64" && ref.base64.trim()) {
          refStrs.push(ref.base64.trim());
        }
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
      if (f.batchMode) {
        payload.texts = f.textsRaw.split("\n").map((s) => s.trim()).filter(Boolean);
      } else {
        payload.text = f.text;
      }
      if (f.source_lang) payload.source_lang = f.source_lang;
      payload.target_lang = f.target_lang;
      const gloss = {};
      f.glossary.forEach((g) => {
        if (g.k.trim() && g.v.trim()) gloss[g.k.trim()] = g.v.trim();
      });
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
      attachAudioInput(f.audio, payload, files);
      payload.language = f.language;
      payload.with_timestamps = Boolean(f.with_timestamps);
      payload.max_new_tokens = Number(f.max_new_tokens);
      payload.max_inference_batch_size = Number(f.max_inference_batch_size);
      payload.response_format = f.response_format;
      payload.sync = Boolean(f.sync);
    } else if (modelId === "qwen3_aligner") {
      isAsync = !f.sync;
      attachAudioInput(f.audio, payload, files);
      payload.text = f.text;
      payload.language = f.language;
      payload.granularity = f.granularity;
      payload.response_format = f.response_format;
      payload.sync = Boolean(f.sync);
    } else if (modelId === "bs_roformer") {
      isAsync = !f.sync;
      attachAudioInput(f.audio, payload, files);
      payload.output_format = f.output_format;
      if (f.output_format === "mp3" || f.output_format === "m4a") {
        payload.bitrate = f.bitrate;
      }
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

  function attachAudioInput(mediaObj, payload, files) {
    if (mediaObj.mode === "file") {
      if (mediaObj.file) {
        files.push({ field: "file", file: mediaObj.file, filename: mediaObj.file.name });
      } else {
        // 代码预览模式下仍给占位文件名，实际提交前会校验 file
        files.push({ field: "file", file: null, filename: "audio.wav", placeholder: true });
      }
    } else if (mediaObj.mode === "url") {
      payload.audio_url = mediaObj.url.trim() || "https://example.com/audio.wav";
    } else {
      payload.audio_base64 = mediaObj.base64.trim() || "data:audio/wav;base64,...";
    }
  }

  /* ================= 工作台渲染与双向绑定 ================= */
  function updateWorkspaceStatusBadge(modelId) {
    const meta = appState.modelsMeta[modelId];
    const badge = $("wsStatusBadge");
    if (!meta) {
      badge.className = "badge";
      badge.textContent = "--";
      return;
    }
    if (meta.resident) {
      badge.className = "badge dark";
      badge.textContent = "驻留显存";
    } else if (meta.disk_ready) {
      badge.className = "badge green";
      badge.textContent = "就绪";
    } else {
      badge.className = "badge red";
      badge.textContent = "未落盘";
    }
  }

  function renderModelWorkspace(modelId) {
    const spec = MODELS[modelId];
    $("wsTitle").textContent = spec.shortName;
    $("wsRepo").textContent = spec.repo;
    $("wsEndpointText").textContent = spec.endpoint;
    $("btnRunModel").textContent = spec.actionLabel;
    $("wsContentTypeHint").textContent = spec.contentTypeHint;
    $("wsRespModeHint").textContent = spec.respModeHint;
    updateWorkspaceStatusBadge(modelId);

    // 保留高级参数折叠状态
    const prevOpen = $("wsFormRoot").querySelector("details.advanced-box")?.open || false;
    $("wsFormRoot").innerHTML = buildFormHtml(modelId);
    const det = $("wsFormRoot").querySelector("details.advanced-box");
    if (det && prevOpen) det.open = true;

    bindFormEvents(modelId);
    renderApiDocs(modelId);
    renderResultPanel(modelId);
    syncRunButtonState(modelId);
  }

  function bindFormEvents(modelId) {
    const root = $("wsFormRoot");
    const f = appState.forms[modelId];

    // 普通字段绑定
    root.querySelectorAll("[data-bind]").forEach((el) => {
      const key = el.dataset.bind;
      const dtype = el.dataset.type || "str";
      const evt = el.tagName === "SELECT" || el.type === "checkbox" ? "change" : "input";
      el.addEventListener(evt, () => {
        if (dtype === "bool") f[key] = el.checked;
        else if (dtype === "int") f[key] = parseInt(el.value, 10) || 0;
        else if (dtype === "float") f[key] = parseFloat(el.value) || 0;
        else if (dtype === "opt-int") f[key] = el.value === "" ? "" : parseInt(el.value, 10);
        else f[key] = el.value;

        // 实时更新单位显示与代码片段
        if (
          (modelId === "minimax_h3" && ["width", "height", "duration_sec", "frame_length", "fps", "use_turbo_lora"].includes(key)) ||
          (modelId === "flux3_klein" && ["width", "height"].includes(key))
        ) {
          updateDynamicUnits(modelId);
        }
        renderCodeSnippet(modelId);
      });
    });

    // 媒体三合一切换与输入
    root.querySelectorAll("[data-media-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [prefix, mode] = btn.dataset.mediaMode.split(":");
        f[prefix].mode = mode;
        renderModelWorkspace(modelId);
      });
    });
    root.querySelectorAll("[data-media-file]").forEach((inp) => {
      inp.addEventListener("change", () => {
        const prefix = inp.dataset.mediaFile;
        f[prefix].file = inp.files && inp.files[0] ? inp.files[0] : null;
        renderModelWorkspace(modelId);
      });
    });
    root.querySelectorAll("[data-media-url]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f[inp.dataset.mediaUrl].url = inp.value;
        renderCodeSnippet(modelId);
      });
    });
    root.querySelectorAll("[data-media-b64]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f[inp.dataset.mediaB64].base64 = inp.value;
        renderCodeSnippet(modelId);
      });
    });

    // 模型专属动态列表事件
    root.querySelectorAll("[data-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const act = btn.dataset.action;
        if (act === "h3-len-mode") {
          f.lengthMode = btn.dataset.val;
          renderModelWorkspace(modelId);
        } else if (act === "flux-add-ref" && f.refs.length < 10) {
          f.refs.push({ mode: "url", url: "", base64: "", file: null });
          renderModelWorkspace(modelId);
        } else if (act === "flux-add-box") {
          f.layout_boxes.push({ id: `obj_${f.layout_boxes.length + 1}`, bboxStr: "200,200,800,800", desc: "" });
          renderModelWorkspace(modelId);
        } else if (act === "mt-mode") {
          f.batchMode = btn.dataset.val === "batch";
          renderModelWorkspace(modelId);
        } else if (act === "mt-add-gloss") {
          f.glossary.push({ k: "", v: "" });
          renderModelWorkspace(modelId);
        }
      });
    });

    // FLUX.3 参考图与布局框
    root.querySelectorAll("[data-ref-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [idx, mode] = btn.dataset.refMode.split(":");
        f.refs[Number(idx)].mode = mode;
        renderModelWorkspace(modelId);
      });
    });
    root.querySelectorAll("[data-ref-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        f.refs.splice(Number(btn.dataset.refDel), 1);
        renderModelWorkspace(modelId);
      });
    });
    root.querySelectorAll("[data-ref-file]").forEach((inp) => {
      inp.addEventListener("change", () => {
        const idx = Number(inp.dataset.refFile);
        f.refs[idx].file = inp.files && inp.files[0] ? inp.files[0] : null;
        renderModelWorkspace(modelId);
      });
    });
    root.querySelectorAll("[data-ref-url]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.refs[Number(inp.dataset.refUrl)].url = inp.value;
        renderCodeSnippet(modelId);
      });
    });
    root.querySelectorAll("[data-ref-b64]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.refs[Number(inp.dataset.refB64)].base64 = inp.value;
        renderCodeSnippet(modelId);
      });
    });
    root.querySelectorAll("[data-box-id]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.layout_boxes[Number(inp.dataset.boxId)].id = inp.value;
        renderCodeSnippet(modelId);
      });
    });
    root.querySelectorAll("[data-box-coords]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.layout_boxes[Number(inp.dataset.boxCoords)].bboxStr = inp.value;
        renderCodeSnippet(modelId);
      });
    });
    root.querySelectorAll("[data-box-desc]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.layout_boxes[Number(inp.dataset.boxDesc)].desc = inp.value;
        renderCodeSnippet(modelId);
      });
    });
    root.querySelectorAll("[data-box-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        f.layout_boxes.splice(Number(btn.dataset.boxDel), 1);
        renderModelWorkspace(modelId);
      });
    });

    // Hy-MT3 术语表
    root.querySelectorAll("[data-gloss-k]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.glossary[Number(inp.dataset.glossK)].k = inp.value;
        renderCodeSnippet(modelId);
      });
    });
    root.querySelectorAll("[data-gloss-v]").forEach((inp) => {
      inp.addEventListener("input", () => {
        f.glossary[Number(inp.dataset.glossV)].v = inp.value;
        renderCodeSnippet(modelId);
      });
    });
    root.querySelectorAll("[data-gloss-del]").forEach((btn) => {
      btn.addEventListener("click", () => {
        f.glossary.splice(Number(btn.dataset.glossDel), 1);
        renderModelWorkspace(modelId);
      });
    });
  }

  function updateDynamicUnits(modelId) {
    const f = appState.forms[modelId];
    const root = $("wsFormRoot");
    if (modelId === "minimax_h3") {
      const units = root.querySelectorAll(".field-unit");
      if (units[0]) units[0].textContent = `${align32(f.width)} px`;
      if (units[1]) units[1].textContent = `${align32(f.height)} px`;
      const effFrames = f.lengthMode === "frames"
        ? align17k5(f.frame_length)
        : align17k5(Number(f.duration_sec || 5) * Number(f.fps || 24));
      const frameBox = root.querySelector(".grid-2 div.input.mono");
      if (frameBox) frameBox.textContent = `${effFrames} f`;
    } else if (modelId === "flux3_klein") {
      const units = root.querySelectorAll(".field-unit");
      if (units[0]) units[0].textContent = `${align16(f.width)} px`;
      if (units[1]) units[1].textContent = `${align16(f.height)} px`;
    }
  }

  /* ================= 右侧 Tab 2: API 接口文档与实时联动代码 ================= */
  function renderApiDocs(modelId) {
    const spec = MODELS[modelId];
    $("wsReqTableBody").innerHTML = spec.reqParams
      .map(
        ([k, t, d, c]) =>
          `<tr><td class="mono">${esc(k)}</td><td class="mono">${esc(t)}</td><td class="mono">${esc(d)}</td><td>${esc(c)}</td></tr>`
      )
      .join("");
    $("wsRespTableBody").innerHTML = spec.respParams
      .map(
        ([k, t, desc]) =>
          `<tr><td class="mono">${esc(k)}</td><td class="mono">${esc(t)}</td><td>${esc(desc)}</td></tr>`
      )
      .join("");
    renderCodeSnippet(modelId);
  }

  function renderCodeSnippet(modelId) {
    if (!MODELS[modelId]) return;
    const { payload, files, isAsync } = buildRequestBundle(modelId);
    const code = generateSnippet({
      modelId,
      origin: appState.origin,
      apiKey: appState.apiKey,
      lang: appState.codeLang,
      payload,
      files,
      isAsync,
    });
    $("wsCodeSnippet").textContent = code;
  }

  /* ================= 运行与异步轮询 ================= */
  function syncRunButtonState(modelId) {
    const run = appState.runs[modelId];
    const running = run && (run.status === "submitting" || run.status === "queued" || run.status === "running");
    $("btnRunModel").disabled = Boolean(running);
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
    const { payload, files } = buildRequestBundle(modelId);

    // 客户端基础校验（音频必填检查）
    if (["qwen3_asr", "qwen3_aligner", "bs_roformer"].includes(modelId)) {
      const media = appState.forms[modelId].audio;
      if (media.mode === "file" && !media.file) {
        toast("请选择输入文件", "err");
        return;
      }
      if (media.mode === "url" && !media.url.trim()) {
        toast("请输入媒体 URL", "err");
        return;
      }
      if (media.mode === "base64" && !media.base64.trim()) {
        toast("请输入 Base64 数据", "err");
        return;
      }
    }
    if (modelId === "qwen3_aligner" && !appState.forms.qwen3_aligner.text.trim()) {
      toast("请输入待对齐原文", "err");
      return;
    }

    const realFiles = files.filter((f) => !f.placeholder && f.file);
    const useMultipart = realFiles.length > 0;

    // 切回运行结果 Tab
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
        fetchOpts = {
          method: "POST",
          headers: authHeaders(),
          body: fd,
        };
      } else {
        fetchOpts = {
          method: "POST",
          headers: authHeaders({ "Content-Type": "application/json" }),
          body: JSON.stringify(payload),
        };
      }

      const resp = await fetch(`${appState.origin}${spec.endpoint}`, fetchOpts);
      if (!resp.ok) {
        throw new Error(await parseErrorResponse(resp));
      }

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
      if (ctype.includes("application/json")) {
        runObj.data = await resp.json();
      } else {
        runObj.rawText = await resp.text();
        runObj.rawFormat = payload.response_format || "text";
      }
      syncRunButtonState(modelId);
      if (appState.route === modelId) renderResultPanel(modelId);
      refreshAllStatus();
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
        const r = await fetch(`${appState.origin}/api/v1/tasks/${taskId}`, {
          headers: authHeaders(),
        });
        if (!r.ok) return;
        const task = await r.json();
        runObj.status = task.status;

        if (task.status === "succeeded") {
          clearRunTimers(modelId);
          runObj.data = task.result;
          syncRunButtonState(modelId);
          if (appState.route === modelId) renderResultPanel(modelId);
          refreshAllStatus();
          toast(`${MODELS[modelId].shortName} 完成`, "ok");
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

  /* ================= 右侧 Tab 1: 原生预览器渲染 ================= */
  function renderResultPanel(modelId) {
    const root = $("wsResultRoot");
    const run = appState.runs[modelId];

    if (!run) {
      root.innerHTML = `
        <div class="empty-state">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><polygon points="5 3 19 12 5 21 5 3"/></svg>
          <span>等待执行</span>
        </div>
      `;
      return;
    }

    if (run.status === "submitting" || run.status === "queued" || run.status === "running") {
      const elapsed = fmtDuration((Date.now() - run.startedAt) / 1000);
      root.innerHTML = `
        <div class="empty-state">
          <div class="spinner"></div>
          <div class="timer-mono">${elapsed}</div>
          <div class="badges-row">
            <span class="badge amber" data-live-status>${esc(run.status)}</span>
            ${run.taskId ? `<span class="badge mono">${esc(run.taskId)}</span>` : ""}
          </div>
        </div>
      `;
      return;
    }

    if (run.status === "failed") {
      root.innerHTML = `
        <div class="result-toolbar">
          <span class="badge red">失败</span>
          ${run.taskId ? `<span class="mono">${esc(run.taskId)}</span>` : ""}
        </div>
        <div class="err-banner">${esc(run.error)}</div>
      `;
      return;
    }

    // 纯文本返回（text / srt / vtt）
    if (run.rawText !== null && run.rawText !== undefined) {
      const ext = run.rawFormat || "txt";
      root.innerHTML = `
        <div class="result-toolbar">
          <div class="badges-row">
            <span class="badge green">完成</span>
            <span class="badge mono">${esc(ext)}</span>
          </div>
          <div class="badges-row">
            <button type="button" class="btn sm" id="btnCopyRaw">复制</button>
            <button type="button" class="btn sm primary" id="btnDlRaw">下载 .${esc(ext)}</button>
          </div>
        </div>
        <pre class="text-output-box mono">${esc(run.rawText)}</pre>
      `;
      $("btnCopyRaw").addEventListener("click", () => copyText(run.rawText));
      $("btnDlRaw").addEventListener("click", () => downloadTextFile(`${modelId}.${ext}`, run.rawText));
      return;
    }

    const d = run.data || {};
    if (modelId === "minimax_h3") {
      root.innerHTML = `
        <div class="result-toolbar">
          <div class="meta-strip">
            <span class="badge green">完成</span>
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
      root.innerHTML = `
        <div class="result-toolbar">
          <div class="meta-strip">
            <span class="badge green">完成</span>
            <span class="meta-chip">${imgs.length} 张</span>
            <span class="meta-chip">${d.num_inference_steps} steps</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
        </div>
        <div class="image-grid">
          ${imgs
            .map(
              (im) => `
              <div class="image-tile">
                <img src="${esc(im.url)}" alt="${esc(im.filename)}" />
                <div class="image-tile-bar">
                  <span>${im.width}×${im.height} · ${im.seed}</span>
                  <div class="badges-row">
                    <button type="button" class="btn sm" data-pipe-h3="${esc(im.url)}">送 H3 首帧</button>
                    <a class="btn sm primary" href="${esc(im.url)}" target="_blank" rel="noopener" download="${esc(im.filename)}">下载</a>
                  </div>
                </div>
              </div>
            `
            )
            .join("")}
        </div>
      `;
      root.querySelectorAll("[data-pipe-h3]").forEach((btn) => {
        btn.addEventListener("click", () => {
          appState.forms.minimax_h3.first_frame = { mode: "url", url: btn.dataset.pipeH3, base64: "", file: null };
          navigate("minimax_h3");
          toast("已填入 MiniMax-H3 首帧", "ok");
        });
      });
    } else if (modelId === "hy_mt3") {
      const list = d.translations || [];
      const singleMode = list.length <= 1;
      const body = singleMode
        ? `<div class="text-output-box">${esc(d.translated_text ?? list[0] ?? "")}</div>`
        : `<table class="batch-table"><thead><tr><th>#</th><th>译文</th></tr></thead><tbody>${list
            .map((t, i) => `<tr><td class="mono">${i + 1}</td><td>${esc(t)}</td></tr>`)
            .join("")}</tbody></table>`;
      root.innerHTML = `
        <div class="result-toolbar">
          <div class="meta-strip">
            <span class="badge green">完成</span>
            <span class="meta-chip">${esc(d.target_lang)}</span>
            <span class="meta-chip">${d.count} 条</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
          <button type="button" class="btn sm primary" id="btnCopyMt">复制译文</button>
        </div>
        ${body}
      `;
      $("btnCopyMt").addEventListener("click", () => copyText(list.join("\n")));
    } else if (modelId === "qwen3_asr") {
      const ts = d.timestamps || [];
      root.innerHTML = `
        <div class="result-toolbar">
          <div class="meta-strip">
            <span class="badge green">完成</span>
            <span class="meta-chip">${esc(d.language || d.requested_language || "auto")}</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
          <div class="badges-row">
            <button type="button" class="btn sm" id="btnAsrToMt">送 Hy-MT3</button>
            <button type="button" class="btn sm" id="btnAsrToAlign">送 Aligner</button>
            ${d.srt ? `<button type="button" class="btn sm" id="btnDlSrt">SRT</button>` : ""}
            ${d.vtt ? `<button type="button" class="btn sm" id="btnDlVtt">VTT</button>` : ""}
            <button type="button" class="btn sm primary" id="btnCopyAsr">复制文本</button>
          </div>
        </div>
        <div class="text-output-box">${esc(d.text || "")}</div>
        ${
          ts.length > 0
            ? `<div class="ts-chips">${ts
                .map(
                  (t) =>
                    `<span class="ts-chip"><span>${esc(t.text)}</span><span class="ts-time">${Number(t.start_time).toFixed(2)}s</span></span>`
                )
                .join("")}</div>`
            : ""
        }
      `;
      $("btnCopyAsr").addEventListener("click", () => copyText(d.text || ""));
      $("btnAsrToMt").addEventListener("click", () => {
        appState.forms.hy_mt3.batchMode = false;
        appState.forms.hy_mt3.text = d.text || "";
        navigate("hy_mt3");
      });
      $("btnAsrToAlign").addEventListener("click", () => {
        appState.forms.qwen3_aligner.text = d.text || "";
        navigate("qwen3_aligner");
      });
      if (d.srt) $("btnDlSrt").addEventListener("click", () => downloadTextFile("qwen3_asr.srt", d.srt));
      if (d.vtt) $("btnDlVtt").addEventListener("click", () => downloadTextFile("qwen3_asr.vtt", d.vtt));
    } else if (modelId === "qwen3_aligner") {
      const items = d.alignments || [];
      root.innerHTML = `
        <div class="result-toolbar">
          <div class="meta-strip">
            <span class="badge green">完成</span>
            <span class="meta-chip">${esc(d.language)}</span>
            <span class="meta-chip">${esc(d.granularity)}</span>
            <span class="meta-chip">${items.length} units</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
          <div class="badges-row">
            <button type="button" class="btn sm" id="btnAlSrt">SRT</button>
            <button type="button" class="btn sm" id="btnAlVtt">VTT</button>
            <button type="button" class="btn sm primary" id="btnAlJson">JSON</button>
          </div>
        </div>
        <div class="ts-chips">
          ${items
            .map(
              (t) =>
                `<span class="ts-chip"><span>${esc(t.text)}</span><span class="ts-time">${Number(t.start_time).toFixed(2)}–${Number(t.end_time).toFixed(2)}s</span></span>`
            )
            .join("")}
        </div>
      `;
      $("btnAlSrt").addEventListener("click", () => downloadTextFile("alignment.srt", d.srt || ""));
      $("btnAlVtt").addEventListener("click", () => downloadTextFile("alignment.vtt", d.vtt || ""));
      $("btnAlJson").addEventListener("click", () => downloadTextFile("alignment.json", JSON.stringify(d, null, 2)));
    } else if (modelId === "bs_roformer") {
      const stems = d.stems || [];
      root.innerHTML = `
        <div class="result-toolbar">
          <div class="meta-strip">
            <span class="badge green">完成</span>
            <span class="meta-chip">${esc((d.output_format || "").toUpperCase())}</span>
            <span class="meta-chip">${d.sample_rate} Hz</span>
            <span class="meta-chip">${d.elapsed_sec}s</span>
          </div>
        </div>
        ${stems
          .map(
            (s) => `
            <div class="stem-card">
              <div class="field-head">
                <span class="field-label">${esc(s.stem)}</span>
                <a class="btn sm primary" href="${esc(s.url)}" target="_blank" rel="noopener" download="${esc(s.filename)}">下载</a>
              </div>
              <audio controls src="${esc(s.url)}"></audio>
            </div>
          `
          )
          .join("")}
      `;
    }

    // 统一追加可折叠原始 JSON 查看
    const rawDet = document.createElement("details");
    rawDet.className = "advanced-box";
    rawDet.innerHTML = `
      <summary><span>原始 JSON</span>${chevronSvg()}</summary>
      <pre class="code-pre" style="max-height:260px">${esc(JSON.stringify(d, null, 2))}</pre>
    `;
    root.appendChild(rawDet);
  }

  /* ================= 任务队列页 ================= */
  async function refreshTasks() {
    try {
      const qs = new URLSearchParams({ limit: "100" });
      if (appState.taskFilter) qs.set("status", appState.taskFilter);
      const r = await fetch(`${appState.origin}/api/v1/tasks?${qs.toString()}`, {
        headers: authHeaders(),
      });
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
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:32px">暂无任务</td></tr>`;
      return;
    }

    tbody.innerHTML = appState.tasksList
      .map((t) => {
        const badgeCls =
          t.status === "succeeded" ? "green" : t.status === "failed" ? "red" : "amber";
        const modelName = MODELS[t.model] ? MODELS[t.model].shortName : t.model;
        const summary = Object.entries(t.params_summary || {})
          .slice(0, 3)
          .map(([k, v]) => `${k}=${v}`)
          .join(" · ");
        const canDel = t.status === "succeeded" || t.status === "failed";
        return `
          <tr>
            <td class="mono">${esc(t.task_id)}</td>
            <td>${esc(modelName)}</td>
            <td><span class="badge ${badgeCls}">${esc(t.status)}</span></td>
            <td class="mono" style="max-width:260px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(summary)}</td>
            <td class="mono">${t.elapsed_sec != null ? `${t.elapsed_sec}s` : "--"}</td>
            <td class="mono">${fmtTime(t.created_at)}</td>
            <td>
              <div class="badges-row">
                ${t.status === "succeeded" ? `<button type="button" class="btn sm" data-view-task="${esc(t.task_id)}">查看</button>` : ""}
                ${canDel ? `<button type="button" class="btn sm danger-ghost" data-del-task="${esc(t.task_id)}">删除</button>` : ""}
              </div>
            </td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll("[data-view-task]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const task = appState.tasksList.find((x) => x.task_id === btn.dataset.viewTask);
        if (!task || !MODELS[task.model]) return;
        appState.runs[task.model] = {
          status: "succeeded",
          startedAt: Date.now(),
          taskId: task.task_id,
          data: task.result,
          rawText: null,
          rawFormat: null,
          error: null,
        };
        setOutputTab("result");
        navigate(task.model);
      });
    });

    tbody.querySelectorAll("[data-del-task]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        try {
          const r = await fetch(`${appState.origin}/api/v1/tasks/${btn.dataset.delTask}`, {
            method: "DELETE",
            headers: authHeaders(),
          });
          if (!r.ok) throw new Error(await parseErrorResponse(r));
          toast("已删除", "ok");
          refreshTasks();
          refreshAllStatus();
        } catch (err) {
          toast(err.message, "err");
        }
      });
    });
  }

  /* ================= Tab 切换与全局绑定 ================= */
  function setOutputTab(tab) {
    appState.outTab = tab;
    document.querySelectorAll("[data-out-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.outTab === tab);
    });
    $("pane-result").classList.toggle("hidden", tab !== "result");
    $("pane-api").classList.toggle("hidden", tab !== "api");
    if (tab === "api" && MODELS[appState.route]) {
      renderCodeSnippet(appState.route);
    }
  }

  function bindGlobalEvents() {
    $("btnMobileMenu").addEventListener("click", () => {
      $("sidebar").classList.toggle("open");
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

    $("btnTopUnload").addEventListener("click", () => unloadVram(null));
    $("btnUnloadOverview").addEventListener("click", () => unloadVram(null));
    $("btnRefreshOverview").addEventListener("click", () => refreshAllStatus(true));
    $("btnCopyOrigin").addEventListener("click", () => copyText(appState.origin));

    document.querySelectorAll('.sidebar .nav-item[data-route]').forEach((btn) => {
      btn.addEventListener("click", () => navigate(btn.dataset.route));
    });

    document.querySelectorAll("[data-out-tab]").forEach((btn) => {
      btn.addEventListener("click", () => setOutputTab(btn.dataset.outTab));
    });

    $("wsEndpointBtn").addEventListener("click", () => {
      const spec = MODELS[appState.route];
      if (spec) copyText(`${appState.origin}${spec.endpoint}`);
    });

    $("codeLangTabs").querySelectorAll("[data-code-lang]").forEach((btn) => {
      btn.addEventListener("click", () => {
        appState.codeLang = btn.dataset.codeLang;
        $("codeLangTabs").querySelectorAll("[data-code-lang]").forEach((b) => {
          b.classList.toggle("active", b.dataset.codeLang === appState.codeLang);
        });
        if (MODELS[appState.route]) renderCodeSnippet(appState.route);
      });
    });

    $("btnCopyCode").addEventListener("click", () => {
      copyText($("wsCodeSnippet").textContent || "");
    });

    $("btnRunModel").addEventListener("click", runCurrentModel);

    $("btnResetModel").addEventListener("click", () => {
      const id = appState.route;
      if (!MODELS[id]) return;
      appState.forms[id] = defaultFormState()[id];
      renderModelWorkspace(id);
      toast("已重置", "ok");
    });

    $("taskFilterGroup").querySelectorAll("[data-task-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        appState.taskFilter = btn.dataset.taskFilter;
        $("taskFilterGroup").querySelectorAll("[data-task-filter]").forEach((b) => {
          b.classList.toggle("active", b.dataset.taskFilter === appState.taskFilter);
        });
        refreshTasks();
      });
    });

    $("btnRefreshTasks").addEventListener("click", refreshTasks);

    // 快捷键 Cmd/Ctrl + Enter 执行当前模型
    document.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && MODELS[appState.route]) {
        e.preventDefault();
        runCurrentModel();
      }
    });
  }

  /* ================= 启动 ================= */
  initAuth();
  renderSidebarModels();
  bindGlobalEvents();
  refreshAllStatus();
  setInterval(() => {
    refreshAllStatus(false);
    if (appState.route === "tasks") refreshTasks();
  }, 15000);
})();

// Vue 3 + Vite 构建产物端到端浏览器布局几何与交互契约全量验收测试
// 运行方式：node --test tests/workspace.test.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { after, before, test } = require("node:test");
const { chromium } = require(path.resolve(__dirname, "../frontend/node_modules/playwright-core"));

const distRoot = path.resolve(__dirname, "../frontend/dist");
const MODEL_IDS = [
  "minimax_h3",
  "flux3_klein",
  "hy_mt3",
  "qwen3_asr",
  "qwen3_aligner",
  "bs_roformer",
];

function resolveBrowserExecutable() {
  if (process.env.CHROME_PATH && fs.existsSync(process.env.CHROME_PATH)) {
    return process.env.CHROME_PATH;
  }
  const candidates = [
    "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
    "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
    "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  ];
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return undefined;
}

function guessContentType(filePath) {
  const ext = path.extname(filePath).toLowerCase();
  if (ext === ".html") return "text/html; charset=utf-8";
  if (ext === ".js") return "application/javascript; charset=utf-8";
  if (ext === ".css") return "text/css; charset=utf-8";
  if (ext === ".svg") return "image/svg+xml";
  if (ext === ".json") return "application/json; charset=utf-8";
  return "application/octet-stream";
}

let browser;
before(async () => {
  const executablePath = resolveBrowserExecutable();
  browser = await chromium.launch({
    headless: true,
    ...(executablePath ? { executablePath } : {}),
  });
});

after(async () => {
  await browser?.close();
});

function buildDefaultState() {
  const models = {};
  for (const id of MODEL_IDS) {
    models[id] = {
      id,
      name: id,
      repo: `org/${id}`,
      category: "ai",
      endpoint: `/api/v1/${id.replace("_", "-")}/run`,
      default_async: true,
      vram_hint_gb: 12,
      ram_hint_gb: 14,
      isolated_venv: false,
      disk_ready: true,
      drive_checked: true,
      drive_ready: true,
      local_disk_ready: false,
      needs_disk_sync: true,
      local_cached_gb: 0,
      total_size_gb: 12,
      disk_sync: { status: "idle", progress_pct: 0, copied_gb: 0, total_gb: 12, speed_mb_s: 0, done_files: 0, total_files: 2, seq: 0 },
      resident: false,
      in_vram: false,
      in_ram: false,
      device_detail: "unloaded",
      evidence: {},
      model_dir: `/content/drive/${id}`,
      missing_files: [],
    };
  }
  return {
    health: {
      status: "ok",
      version: "5.0.0",
      boot_id: "boot_test_node",
      uptime_sec: 120,
      cuda_available: true,
      gpu_name: "NVIDIA L4 (22.5 GB)",
      vram_used_gb: 2.4,
      vram_free_gb: 20.1,
      vram_total_gb: 22.5,
      vram_utilization_pct: 10.6,
      gpu_utilization_pct: 8,
      ram_used_gb: 12.0,
      ram_free_gb: 40.0,
      ram_total_gb: 52.0,
      ram_utilization_pct: 23.0,
      disk_used_gb: 24.0,
      disk_free_gb: 96.0,
      disk_total_gb: 120.0,
      disk_utilization_pct: 20.0,
      vram_models: [],
      ram_models: [],
      uncertain_models: [],
      model_states: {},
      busy: false,
      resource_op: { status: "idle" },
      disk_ops: {},
      subservices: {},
      queue_length: 0,
      running_tasks: 0,
      total_tasks: 45,
    },
    models,
    activeTasks: [],
    apiCalls: [],
    tasksTotal: 45,
  };
}

async function openVueApp(t, state, startPath = "/", viewport = { width: 1440, height: 900 }) {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  const pageErrors = [];
  page.on("pageerror", (err) => pageErrors.push(err.message));
  t.after(async () => {
    await context.close();
    assert.deepEqual(pageErrors, []);
  });

  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.hostname !== "gateway.test") return route.abort();

    if (url.pathname === "/api/v1/system/health") {
      return route.fulfill({ json: state.health });
    }
    if (url.pathname === "/api/v1/system/models") {
      return route.fulfill({
        json: {
          vram_models: state.health.vram_models,
          ram_models: state.health.ram_models,
          uncertain_models: [],
          models: MODEL_IDS.map((id) => state.models[id]),
        },
      });
    }
    if (url.pathname.startsWith("/api/v1/system/")) {
      const body = route.request().postDataJSON?.() || {};
      state.apiCalls.push({ path: url.pathname, body });
      return route.fulfill({
        status: 202,
        json: { accepted: true, cleared_models: [body.model], freed_gb: 12.4 },
      });
    }
    if (url.pathname === "/api/v1/tasks") {
      state.apiCalls.push({ path: url.pathname, query: url.search });
      if (url.searchParams.get("active") === "true") {
        return route.fulfill({
          json: {
            items: state.activeTasks,
            tasks: state.activeTasks,
            count: state.activeTasks.length,
            total: state.activeTasks.length,
            page: 1,
            page_size: 20,
            next_cursor: null,
          },
        });
      }
      const p = Number(url.searchParams.get("page") || "1");
      const size = Number(url.searchParams.get("page_size") || "20");
      const items = [
        {
          task_id: `task_page${p}_ephemeral_01`,
          node_boot_id: "old_colab_boot",
          model: "minimax_h3",
          mode: "async",
          endpoint: "POST /api/v1/minimax-h3/generations",
          status: "succeeded",
          seq: 3,
          created_at: 1733620000,
          elapsed_sec: 38.4,
          params_summary: { prompt: "Rainy neon street", size: "1344x768" },
          request_details: { prompt: "Rainy neon street", xss_probe: "<script>window.__xss=1</script>" },
          timeline: [],
          vram_snapshot: {},
          has_ephemeral_media: true,
          media_available: false,
          media_files: ["minimax_h3_task_page1.mp4"],
          result: { width: 1344, height: 768, frame_length: 124, seed: 42 },
        },
      ];
      return route.fulfill({
        json: {
          items,
          tasks: items,
          count: items.length,
          total: state.tasksTotal,
          page: p,
          page_size: size,
          next_cursor: null,
        },
      });
    }
    if (url.pathname.startsWith("/api/v1/tasks/")) {
      const tid = url.pathname.split("/").pop();
      const activeHit = state.activeTasks.find((a) => a.task_id === tid);
      if (activeHit) return route.fulfill({ json: activeHit });
      return route.fulfill({
        json: {
          task_id: tid,
          node_boot_id: "old_colab_boot",
          model: "minimax_h3",
          mode: "async",
          endpoint: "POST /api/v1/minimax-h3/generations",
          status: "succeeded",
          seq: 3,
          created_at: 1733620000,
          elapsed_sec: 38.4,
          params_summary: { prompt: "Rainy neon street" },
          request_details: { prompt: "Rainy neon street", xss_probe: "<script>window.__xss=1</script>" },
          timeline: [
            { ts: 1733620000, elapsed_sec: 0, stage: "等待调度", status: "info", message: "已入队" },
            { ts: 1733620038, elapsed_sec: 38.4, stage: "完成", status: "ok", message: "推理结果已落库" },
          ],
          vram_snapshot: { before: { vram_used_gb: 18.2 }, after: { vram_used_gb: 18.4 } },
          has_ephemeral_media: true,
          media_available: false,
          media_files: ["minimax_h3_task_page1.mp4"],
          result: { width: 1344, height: 768, frame_length: 124, seed: 42 },
        },
      });
    }

    const rel = url.pathname.replace(/^\/+/, "");
    const candidate = rel ? path.join(distRoot, rel) : path.join(distRoot, "index.html");
    if (rel && fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
      return route.fulfill({
        status: 200,
        contentType: guessContentType(candidate),
        body: fs.readFileSync(candidate),
      });
    }
    const indexHtml = path.join(distRoot, "index.html");
    return route.fulfill({
      status: 200,
      contentType: "text/html; charset=utf-8",
      body: fs.readFileSync(indexHtml),
    });
  });

  await page.goto(`http://gateway.test${startPath}`);
  return page;
}

const ARROW_RE = /[→←↑↓▶▼▾▸◄►]/;

test("Legacy URL keys are discarded and copyable examples contain only public input", async (t) => {
  const start = "/models/hy_mt3?keep=1&api_key=query&api_key=second#api_key=fragment&tab=docs";
  const page = await openVueApp(t, buildDefaultState(), start);
  const storageKey = "ai_studio_gateway_api_key";
  const auth = page.getByTestId("topbar-auth-pill");
  await auth.waitFor();
  assert.equal(page.url(), "http://gateway.test/models/hy_mt3?keep=1#tab=docs");
  assert.equal(await page.evaluate((k) => localStorage.getItem(k), storageKey), null);

  const key = require("node:crypto").randomUUID();
  await auth.click();
  await page.locator('.auth-dialog input[type="password"]').fill(key);
  const base = page.locator('.auth-dialog input[type="text"]');
  await base.fill("https://gateway.test/?api_key=example");
  await page.getByRole("button", { name: "保存连接" }).click();
  assert.equal(await page.evaluate((k) => localStorage.getItem(k), storageKey), null);
  await base.fill("");
  await page.getByRole("button", { name: "保存连接" }).click();

  const health = page.waitForRequest("**/api/v1/system/health*");
  await page.goto("http://gateway.test" + start);
  await auth.waitFor();
  assert.equal((await health).headers()["x-api-key"], key);
  assert.equal(await page.evaluate((k) => localStorage.getItem(k), storageKey), key);
  assert.ok(!page.url().includes("api_key"));
  const privateInput = "private input https://example.invalid/media?sig=private-link";
  await page.locator('[data-testid="composer-dock"] textarea').fill(privateInput);
  for (const id of ["hy_mt3", ...MODEL_IDS.filter((m) => m !== "hy_mt3")]) {
    if (id !== "hy_mt3") await page.goto("http://gateway.test/models/" + id);
    await page.getByRole("button", { name: "API 文档", exact: true }).click();
    for (const lang of ["cURL", "Python", "TypeScript"]) {
      await page.getByRole("button", { name: lang, exact: true }).click();
      const snippet = await page.locator(".api-doc-scroll .md-code-block pre").first().textContent();
      assert.ok(snippet.includes("API_KEY") && snippet.includes("GATEWAY_URL"));
      assert.ok(!snippet.includes(key) && !snippet.includes("private-link") && !snippet.includes("gateway.test"));
      if (["qwen3_asr", "qwen3_aligner", "bs_roformer"].includes(id)) {
        assert.match(snippet, /sample\.wav/);
      }
    }
  }
});

test("Global 56px TopBar, 92px Rail, 0px card shift, failed outline, hover-red delete, and L4 device_bytes tooltip", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/");
  await page.locator('[data-testid="overview-models-grid"] .model-card').first().waitFor();

  // 1. 核验全局 56px TopBar、92px 左侧栏与 100dvh 零外滚
  const shellAudit = await page.evaluate(() => {
    const topbar = document.querySelector('[data-testid="global-topbar"]').getBoundingClientRect();
    const rail = document.querySelector(".nav-rail").getBoundingClientRect();
    const buttons = Array.from(document.querySelectorAll("button")).map((b) => b.textContent || "");
    return {
      topbarH: Math.round(topbar.height),
      railW: Math.round(rail.width),
      scrollHeight: document.scrollingElement.scrollHeight,
      innerHeight: window.innerHeight,
      fileInputs: document.querySelectorAll('input[type="file"]').length,
      buttonTexts: buttons,
    };
  });
  assert.equal(shellAudit.topbarH, 56, "全局 TopBar 高度应严格为 56px");
  assert.equal(shellAudit.railW, 92, "左侧常驻导航栏宽度应严格为 92px");
  assert.equal(shellAudit.scrollHeight, shellAudit.innerHeight);
  assert.equal(shellAudit.fileInputs, 0);
  assert.ok(shellAudit.buttonTexts.some((txt) => txt.includes("复制地址")));
  assert.ok(shellAudit.buttonTexts.some((txt) => txt.includes("Docs")));
  assert.ok(shellAudit.buttonTexts.every((txt) => !ARROW_RE.test(txt)), "全站按钮严禁使用箭头字符");

  const measureCards = async () =>
    page.locator('[data-testid="overview-models-grid"] .model-card').evaluateAll((els) =>
      els.map((el) => {
        const r = el.getBoundingClientRect();
        return { id: el.getAttribute("data-model-id"), w: Math.round(r.width), h: Math.round(r.height) };
      }),
    );

  const baselineBoxes = await measureCards();
  assert.equal(baselineBoxes.length, 6);

  // 2. 验证上次拉盘失败时：浅红描边 + 错误原因 Tooltip + 点击直接重新拉取 + 0px 变形
  state.health.disk_ops.minimax_h3 = {
    status: "failed",
    error: "SSD 空间不足，已保留断点",
    progress_pct: 25,
    copied_gb: 3,
    total_gb: 12,
    speed_mb_s: 0,
    done_files: 0,
    total_files: 5,
    seq: 2,
  };
  await page.locator('[data-testid="rescan-drive-btn"]').click();
  const h3DiskBtn = page.locator('.model-card[data-model-id="minimax_h3"] .slot-disk');
  await page.locator('.model-card[data-model-id="minimax_h3"] .slot-disk.is-failed-outline').waitFor();
  assert.equal((await h3DiskBtn.innerText()).trim(), "拉取磁盘");
  assert.match(await h3DiskBtn.getAttribute("title"), /SSD 空间不足/);
  assert.deepEqual(await measureCards(), baselineBoxes);

  // 3. 验证拉取中 (42%)：锁定 disabled 禁取消 + 0px 变形
  state.health.disk_ops.minimax_h3 = {
    status: "running",
    progress_pct: 42,
    speed_mb_s: 168.5,
    eta_sec: 18,
    copied_gb: 5.0,
    total_gb: 12.0,
    done_files: 1,
    total_files: 5,
    seq: 4,
  };
  await page.locator('[data-testid="rescan-drive-btn"]').click();
  await h3DiskBtn.filter({ hasText: "拉取 42%" }).waitFor();
  assert.equal(await h3DiskBtn.isDisabled(), true);
  assert.deepEqual(await measureCards(), baselineBoxes);

  // 4. 验证落盘完成：绿底「已落盘」 -> 悬浮变红「删除缓存」
  delete state.health.disk_ops.minimax_h3;
  state.models.minimax_h3.local_disk_ready = true;
  state.models.minimax_h3.local_cached_gb = 12.4;
  await page.locator('[data-testid="rescan-drive-btn"]').click();
  await h3DiskBtn.filter({ hasText: "已落盘" }).waitFor();
  await h3DiskBtn.hover();
  await h3DiskBtn.filter({ hasText: "删除缓存" }).waitFor();
  assert.deepEqual(await measureCards(), baselineBoxes);
  await h3DiskBtn.click();
  assert.ok(state.apiCalls.some((c) => c.path === "/api/v1/system/disk/clear" && c.body.model === "minimax_h3"));

  // 5. 验证 L4 受管显存：显示「受管显存」，Tooltip 含 CUDA / CPU 物理权重字节分布，悬浮变红「退回内存」
  state.models.flux3_klein.local_disk_ready = true;
  state.models.flux3_klein.in_ram = false;
  state.models.flux3_klein.in_vram = true;
  state.models.flux3_klein.device_detail = "cuda:auto_offload";
  state.models.flux3_klein.evidence = {
    device_bytes: {
      "cuda:0": 2 * 1024 ** 3,
      cpu: 18 * 1024 ** 3,
    },
  };
  await page.locator('[data-testid="rescan-drive-btn"]').click();
  const fluxVramBtn = page.locator('.model-card[data-model-id="flux3_klein"] .slot-vram');
  await fluxVramBtn.filter({ hasText: "受管显存" }).waitFor();
  const vramTooltip = await fluxVramBtn.getAttribute("title");
  assert.match(vramTooltip, /CUDA 2\.00 GiB/);
  assert.match(vramTooltip, /CPU 18\.00 GiB/);
  await fluxVramBtn.hover();
  await fluxVramBtn.filter({ hasText: "退回内存" }).waitFor();
  assert.deepEqual(await measureCards(), baselineBoxes);
});

test("All 6 workspaces follow legacy layouts (translate split panes, visual and audio top input card), in-place Stop · 38%, URL popover 0px shift, and unclipped secondary params", async (t) => {
  const state = buildDefaultState();
  for (const id of MODEL_IDS) {
    state.models[id].local_disk_ready = true;
    state.models[id].in_ram = true;
    state.models[id].in_vram = true;
  }
  state.activeTasks = [
    {
      task_id: "live_flux_38",
      model: "flux3_klein",
      mode: "async",
      status: "running",
      seq: 5,
      created_at: Date.now() / 1000 - 4,
      elapsed_sec: 4.1,
      progress: { stage: "扩散采样中", progress_pct: 38 },
      params_summary: {},
      request_details: {},
      timeline: [],
      vram_snapshot: {},
      has_ephemeral_media: false,
    },
  ];

  const page = await openVueApp(t, state, "/models/minimax_h3");

  // 模拟本标签页先前提交的任务。重新载入后恢复它的进度和停止按钮。
  await page.evaluate(() => {
    sessionStorage.setItem("workspace-task:http://gateway.test:flux3_klein", "my-flux-request");
    sessionStorage.setItem("workspace-task:http://gateway.test:flux3_klein:id", "live_flux_38");
  });

  for (const id of MODEL_IDS) {
    await page.goto(`http://gateway.test/models/${id}`);
    await page.locator('[data-testid="workspace-topbar"]').waitFor();

    // 1. 核验工作台按老版布局排布且外层 0 溢出：
    //    翻译 = 左原文 / 右译文双栏；视觉创作与音视频 = 上输入卡 + 下结果
    const layoutGeometry = await page.evaluate(() => {
      const vp = document.querySelector('[data-testid="result-viewport"]').getBoundingClientRect();
      const dock = document.querySelector('[data-testid="composer-dock"]').getBoundingClientRect();
      const buttons = Array.from(document.querySelectorAll("button")).map((b) => b.textContent || "");
      return {
        scrollHeight: document.scrollingElement.scrollHeight,
        innerHeight: window.innerHeight,
        fileInputs: document.querySelectorAll('input[type="file"]').length,
        vpTop: vp.top,
        vpBottom: vp.bottom,
        vpLeft: vp.left,
        dockTop: dock.top,
        dockBottom: dock.bottom,
        dockRight: dock.right,
        dockHeight: Math.round(dock.height),
        noArrows: buttons.every((txt) => !/[→←↑↓▶▼▾▸◄►]/.test(txt)),
      };
    });
    assert.equal(layoutGeometry.scrollHeight, layoutGeometry.innerHeight, `${id} 外层视口存在乱滚溢出`);
    assert.equal(layoutGeometry.fileInputs, 0, `${id} 存在原生 file input`);
    const stageKind = id === "hy_mt3" ? "translate" : "flow";
    if (stageKind === "translate") {
      assert.ok(
        layoutGeometry.dockRight <= layoutGeometry.vpLeft + 1 || layoutGeometry.dockBottom <= layoutGeometry.vpTop + 1,
        `${id} 必须为左原文 / 右译文双栏（窄屏上下堆叠）`,
      );
    } else {
      assert.ok(layoutGeometry.dockBottom <= layoutGeometry.vpTop + 1, `${id} 必须为上输入卡 + 下结果`);
    }
    assert.equal(layoutGeometry.noArrows, true, `${id} 按钮存在箭头字符`);

    // 2. 验证 FLUX 运行中主按钮原位切换为红色描边「停止任务 · 38%」
    if (id === "flux3_klein") {
      const runBtn = page.locator('[data-testid="primary-run-btn"]');
      await runBtn.filter({ hasText: "停止任务 · 38%" }).waitFor();
      assert.match(await runBtn.getAttribute("class"), /is-stop/);
    }

    // 3. 验证 MediaPicker URL / Base64 弹出层脱离文档流，不撑高底部 ComposerDock
    const urlBtn = page.getByRole("button", { name: "URL / Base64" }).first();
    if ((await urlBtn.count()) > 0) {
      await urlBtn.click();
      const dockAfterOpen = await page.locator('[data-testid="composer-dock"]').boundingBox();
      assert.equal(Math.round(dockAfterOpen.height), layoutGeometry.dockHeight, `${id} URL 浮层不得改变输入坞高度`);
      await urlBtn.click();
    }

    // 4. 展开「次要参数」并滚动到底部，确认 100% 完整可见无裁剪
    await page.locator('[data-testid="secondary-params-toggle"]').click();
    await page.locator('[data-testid="secondary-params-body"]').waitFor({ state: "visible" });

    const clipAudit = await page.evaluate(() => {
      const scroller = document.querySelector('[data-testid="settings-scroll"]');
      const accBody = document.querySelector('[data-testid="secondary-params-body"]');
      scroller.scrollTop = scroller.scrollHeight;
      const scrollerRect = scroller.getBoundingClientRect();
      const children = Array.from(accBody.querySelectorAll(".param-field, .switch-row"));
      const last = children[children.length - 1];
      const lastRect = last.getBoundingClientRect();
      return {
        fieldCount: children.length,
        accOverflow: window.getComputedStyle(accBody).overflow,
        fullyReachableAtBottom: lastRect.bottom <= scrollerRect.bottom + 2 && lastRect.top >= scrollerRect.top,
      };
    });
    assert.ok(clipAudit.fieldCount >= 1);
    assert.notEqual(clipAudit.accOverflow, "hidden");
    assert.equal(clipAudit.fullyReachableAtBottom, true, `${id} 次要参数滚到底部后末项显示不全`);
  }
});

test("Narrow viewport (< 1080px) converts right settings panel into slide-over drawer without page scroll", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/models/hy_mt3", { width: 960, height: 800 });
  await page.locator('[data-testid="workspace-topbar"]').waitFor();

  const metrics = await page.evaluate(() => ({
    scrollHeight: document.scrollingElement.scrollHeight,
    innerHeight: window.innerHeight,
  }));
  assert.equal(metrics.scrollHeight, metrics.innerHeight);

  const drawerToggle = page.getByRole("button", { name: "参数面板" });
  await drawerToggle.waitFor({ state: "visible" });
  await drawerToggle.click();
  const settingsCol = page.locator('[data-testid="workspace-settings-col"]');
  assert.match(await settingsCol.getAttribute("class"), /drawer-open/);
});

test("Tasks center pagination, detail modal, ephemeral media notice, and XSS-safe JSON block", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/tasks");
  await page.locator('[data-testid="tasks-table"]').waitFor();

  const outer = await page.evaluate(() => ({
    scrollHeight: document.scrollingElement.scrollHeight,
    innerHeight: window.innerHeight,
  }));
  assert.equal(outer.scrollHeight, outer.innerHeight, "任务中心外层必须严格锁定 100dvh 零外滚");

  const pageText = await page.locator('[data-testid="tasks-pagination"]').innerText();
  assert.match(pageText, /共 45 条持久化任务/);
  await page.getByRole("button", { name: "下一页" }).click();
  assert.ok(state.apiCalls.some((c) => c.path === "/api/v1/tasks" && c.query.includes("page=2")));

  await page.locator('[data-testid="open-task-detail-btn"]').first().click();
  const modal = page.locator('[data-testid="task-detail-modal"]');
  await modal.getByText("临时媒体会话已释放").waitFor();
  assert.match(await modal.innerText(), /临时媒体会话已释放/);

  const codeBlocks = await modal.locator(".md-code-block").count();
  assert.ok(codeBlocks >= 3);

  const xssTriggered = await page.evaluate(() => Boolean(window.__xss));
  assert.equal(xssTriggered, false);

  await page.keyboard.press("Escape");
  await modal.waitFor({ state: "hidden" });
});

test("Reviewer #9: Double-clicking disk sync button submits strictly once with immediate optimistic lock", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/");
  const h3DiskBtn = page.locator('.model-card[data-model-id="minimax_h3"] .slot-disk');
  await h3DiskBtn.waitFor({ state: "visible" });

  let releasePoll, pollStarted;
  const held = new Promise((resolve) => { releasePoll = resolve; });
  const polling = new Promise((resolve) => { pollStarted = resolve; });
  await page.route("**/api/v1/system/health", async (route) => {
    const snapshot = structuredClone(state.health);
    pollStarted();
    await held;
    await route.fulfill({ json: snapshot });
  });
  let diskSyncPostCount = 0;
  await page.route("**/api/v1/system/disk/sync", async (route) => {
    diskSyncPostCount++;
    const sync = { status: "running", op_id: "new-transfer", progress_pct: 41, seq: 1 };
    state.health.disk_ops.minimax_h3 = sync;
    await route.fulfill({ status: 202, json: { accepted: true, model: "minimax_h3", sync } });
  });
  await polling;
  await h3DiskBtn.evaluate((btn) => { btn.click(); btn.click(); });
  await page.getByText(/已启动本地 SSD 拉取/).waitFor();
  assert.equal(await h3DiskBtn.isDisabled(), true);
  await h3DiskBtn.evaluate((btn) => btn.click());
  releasePoll();
  await h3DiskBtn.filter({ hasText: "41%" }).waitFor();
  assert.equal(await h3DiskBtn.isDisabled(), true);
  assert.equal(diskSyncPostCount, 1);

});

test("Reviewer #10: At 390px mobile width, settings button on ALL 6 workspaces stays strictly inside viewport", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/models/minimax_h3", { width: 390, height: 844 });

  for (const id of MODEL_IDS) {
    await page.goto(`http://gateway.test/models/${id}`);
    const toggleBtn = page.locator('[data-testid="workspace-drawer-toggle"]');
    await toggleBtn.waitFor({ state: "visible" });

    const audit = await page.evaluate(() => {
      const btn = document.querySelector('[data-testid="workspace-drawer-toggle"]').getBoundingClientRect();
      const topbar = document.querySelector('[data-testid="workspace-topbar"]').getBoundingClientRect();
      const capsules = document.querySelector(".ws-top-capsules").getBoundingClientRect();
      return {
        railWidth: document.querySelector(".nav-rail").getBoundingClientRect().width,
        headerHeight: topbar.height,
        capsuleWidth: document.querySelector(".ws-topbar .slot-disk").getBoundingClientRect().width,
        btnLeft: Math.round(btn.left),
        btnRight: Math.round(btn.right),
        btnWidth: Math.round(btn.width),
        topbarRight: Math.round(topbar.right),
        capsulesRight: Math.round(capsules.right),
        scrollHeight: document.scrollingElement.scrollHeight,
        scrollWidth: document.scrollingElement.scrollWidth,
      };
    });

    assert.equal(audit.railWidth, 92);
    assert.equal(audit.headerHeight, 60);
    assert.ok(audit.capsuleWidth >= 88);
    assert.ok(audit.btnWidth > 20, `${id} 参数面板按钮不可见`);
    assert.ok(audit.btnLeft >= 0 && audit.btnRight <= 390, `${id} 参数面板按钮越出 390px 屏幕: right=${audit.btnRight}`);
    assert.ok(audit.capsulesRight <= 390, `${id} 资源胶囊越出 390px 屏幕: right=${audit.capsulesRight}`);
    assert.equal(audit.scrollHeight, 844, `${id} 在 390x844 下出现外层纵向溢出`);
    assert.ok(audit.scrollWidth <= 390, `${id} 在 390x844 下出现外层横向溢出: ${audit.scrollWidth}`);

    for (const slot of await page.locator(".ws-topbar .res-capsule").all()) {
      await slot.scrollIntoViewIfNeeded();
      assert.ok(await slot.evaluate((el) => {
        const r = el.getBoundingClientRect();
        return el.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2));
      }), id + " 窄屏资源按钮必须能滚入并命中");
    }

    await toggleBtn.click();
    const settingsCol = page.locator('[data-testid="workspace-settings-col"]');
    assert.match(await settingsCol.getAttribute("class"), /drawer-open/);
  }
});

test("Reviewer #11: Clicking Stop on a sync=true pending task cancels backend task and aborts fetch", async (t) => {
  const state = buildDefaultState();
  state.models.hy_mt3.local_disk_ready = true;
  state.models.hy_mt3.in_ram = true;
  state.models.hy_mt3.in_vram = true;

  state.activeTasks = [{ task_id: "other-tab", model: "hy_mt3", status: "running" }];
  const page = await openVueApp(t, state, "/models/hy_mt3");
  await page.locator('[data-testid="primary-run-btn"]').filter({ hasText: "开始翻译" }).waitFor();
  await page.locator('[data-testid="secondary-params-toggle"]').click();
  await page.locator('[data-testid="secondary-params-body"]').getByText("同步阻塞等待响应").click();

  let cancelCalledForId = null;
  let submittedKey;
  let lookups = 0;
  await page.route("**/api/v1/tasks/by-key", async (route) => {
    assert.equal(route.request().headers()["idempotency-key"], submittedKey);
    // 用户在入队前点了停止。第一次查询尚未找到，下一次才返回本页任务。
    await route.fulfill({ contentType: "application/json", json: ++lookups > 1 ? state.activeTasks[1] : null });
  });
  await page.route("**/api/v1/hy-mt3/translations", async (route) => {
    // 模拟后端已登记运行中同步任务并正在执行推理
    submittedKey = route.request().headers()["idempotency-key"];
    state.activeTasks = [
      { task_id: "other-tab", model: "hy_mt3", status: "running" },
      {
        task_id: "sync_mt3_running_77",
        model: "hy_mt3",
        mode: "sync",
        status: "running",
        seq: 2,
        created_at: Date.now() / 1000,
        elapsed_sec: 1.2,
        progress: { stage: "同步生成中", progress_pct: 50 },
        params_summary: {},
        request_details: {},
        timeline: [],
        vram_snapshot: {},
        has_ephemeral_media: false,
      },
    ];
    // 模拟长耗时同步请求
    await new Promise((r) => setTimeout(r, 2500));
    await route.fulfill({ status: 499, json: { error: { code: "task_cancelled", message: "已停止" } } }).catch(() => {});
  });

  await page.route("**/api/v1/tasks/*/cancel", async (route) => {
    const parts = new URL(route.request().url()).pathname.split("/");
    cancelCalledForId = parts[parts.length - 2];
    state.activeTasks = [];
    await route.fulfill({ status: 200, json: { task_id: cancelCalledForId, status: "cancelled" } });
  });

  await page.locator('[data-testid="composer-dock"] textarea').fill("Hello world sync cancellation test");
  const runBtn = page.locator('[data-testid="primary-run-btn"]');
  await runBtn.click();

  await runBtn.filter({ hasText: /停止任务/ }).waitFor();
  await runBtn.click();

  await runBtn.filter({ hasText: /开始翻译/ }).waitFor({ timeout: 3000 });
  assert.equal(cancelCalledForId, "sync_mt3_running_77", "停止同步任务必须调用后端 /api/v1/tasks/{id}/cancel");
});

test("Reviewer #12: Rapidly switching task detail modals never overwrites newer task with slower previous response", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/tasks");

  const twoItems = [
    {
      task_id: "task_slow_first_AAAA",
      node_boot_id: "boot_test_node",
      model: "hy_mt3",
      mode: "async",
      endpoint: "POST /api/v1/hy-mt3/translations",
      status: "succeeded",
      seq: 2,
      created_at: 1733620100,
      elapsed_sec: 1.2,
      params_summary: { text: "SLOW_TASK" },
      request_details: {},
      timeline: [],
      vram_snapshot: {},
      has_ephemeral_media: false,
      media_available: false,
      media_files: [],
      result: { translated_text: "慢响应任务A" },
    },
    {
      task_id: "task_fast_second_BBBB",
      node_boot_id: "boot_test_node",
      model: "flux3_klein",
      mode: "async",
      endpoint: "POST /api/v1/flux3-klein/generations",
      status: "succeeded",
      seq: 2,
      created_at: 1733620200,
      elapsed_sec: 2.5,
      params_summary: { prompt: "FAST_TASK" },
      request_details: {},
      timeline: [],
      vram_snapshot: {},
      has_ephemeral_media: false,
      media_available: false,
      media_files: [],
      result: { seed: 8888 },
    },
  ];

  await page.route("**/api/v1/tasks?*", async (route) => {
    const u = new URL(route.request().url());
    if (u.searchParams.get("active") === "true") {
      return route.fulfill({ json: { items: [], tasks: [], count: 0, total: 0, page: 1, page_size: 20, next_cursor: null } });
    }
    return route.fulfill({
      json: { items: twoItems, tasks: twoItems, count: 2, total: 2, page: 1, page_size: 20, next_cursor: null },
    });
  });

  await page.route("**/api/v1/tasks/task_slow_first_AAAA", async (route) => {
    await new Promise((r) => setTimeout(r, 350));
    await route.fulfill({ json: twoItems[0] }).catch(() => {});
  });
  await page.route("**/api/v1/tasks/task_fast_second_BBBB", async (route) => {
    await new Promise((r) => setTimeout(r, 25));
    await route.fulfill({ json: twoItems[1] });
  });

  await page.getByRole("button", { name: "刷新列表" }).click();
  const detailBtns = page.locator('[data-testid="open-task-detail-btn"]');
  await assert.doesNotReject(() => detailBtns.nth(1).waitFor({ state: "visible" }));

  // 先点开慢响应的 A，不等它返回，立刻关闭并点开快响应的 B
  await detailBtns.nth(0).click();
  await page.keyboard.press("Escape");
  await detailBtns.nth(1).click();

  const modal = page.locator('[data-testid="task-detail-modal"]');
  await modal.getByText("task_fast_second_BBBB").waitFor();
  // 等待超过慢请求 A 的 350ms 延迟，确认弹窗绝不会被 A 覆盖回退
  await new Promise((r) => setTimeout(r, 450));
  const modalText = await modal.innerText();
  assert.match(modalText, /task_fast_second_BBBB/);
  assert.doesNotMatch(modalText, /task_slow_first_AAAA/);
});

test("Slow task details finish polling and render scalar JSON with its original quotes", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/tasks");
  let requests = 0;
  await page.route("**/api/v1/tasks/task_page1_ephemeral_01", async (route) => {
    const first = ++requests === 1;
    if (!first) await new Promise((resolve) => setTimeout(resolve, 2350));
    const task = { task_id: "task_page1_ephemeral_01", model: "hy_mt3", mode: "sync",
      status: first ? "running" : "succeeded", seq: requests, created_at: 1,
      request_details: { format_type: "json" }, params_summary: {}, timeline: [], vram_snapshot: {},
      result: first ? null : { translated_text: '"归档完成"' } };
    await route.fulfill({ json: task });
  });
  await page.locator('[data-testid="open-task-detail-btn"]').first().click();
  const preview = page.locator('.modal-body .md-code-block pre').filter({ hasText: /^"归档完成"$/ });
  await preview.waitFor({ timeout: 8000 });
  assert.equal(requests, 2);
});

test("Reviewer #1, #13, #14: JSON translation uses .md-code-block, FLUX output_quality min is 1, and H3 exposes sync switch", async (t) => {
  const state = buildDefaultState();
  state.models.hy_mt3.local_disk_ready = true;
  state.models.hy_mt3.in_ram = true;
  state.models.hy_mt3.in_vram = true;

  const page = await openVueApp(t, state, "/models/hy_mt3");

  // 1) Hy-MT3 选择 JSON 格式锁定并完成翻译 -> 舞台与详情均采用 .md-code-block 渲染
  await page.route("**/api/v1/hy-mt3/translations", async (route) => {
    const completed = {
      task_id: "mt3_json_task_01",
      model: "hy_mt3",
      mode: "async",
      status: "succeeded",
      seq: 2,
      created_at: Date.now() / 1000,
      elapsed_sec: 0.6,
      params_summary: { format_type: "json" },
      request_details: { format_type: "json", text: '{"hello":"world"}' },
      timeline: [],
      vram_snapshot: {},
      has_ephemeral_media: false,
      media_available: false,
      media_files: [],
      result: { translated_text: '{"hello":"世界","count":2}' },
    };
    state.activeTasks = [completed];
    await route.fulfill({ status: 202, json: { task_id: "mt3_json_task_01", status: "queued" } });
  });

  await page.getByRole("button", { name: "JSON", exact: true }).click();
  await page.locator('[data-testid="composer-dock"] textarea').fill('{"hello":"world","count":2}');
  await page.locator('[data-testid="primary-run-btn"]').click();

  const stageJsonBlock = page.locator('[data-testid="result-viewport"] .md-code-block');
  await stageJsonBlock.waitFor({ state: "visible" });
  assert.match(await stageJsonBlock.innerText(), /"世界"/);

  for (const scalar of ['"译文"', 'false', 'null']) {
    const id = 'scalar-' + scalar.length;
    await page.route("**/api/v1/hy-mt3/translations", (route) => route.fulfill({ json: {
      task_id: id, model: "hy_mt3", status: "succeeded", request_details: { format_type: "json" },
      result: { translated_text: scalar },
    } }));
    await page.locator('[data-testid="primary-run-btn"]').click();
    await stageJsonBlock.locator('pre').getByText(scalar, { exact: true }).waitFor();
  }

  // 2) FLUX.3 画质压缩质量下限必须为 1（与 Schema / API 文档 1~100 完全对齐）
  await page.goto("http://gateway.test/models/flux3_klein");
  await page.locator('[data-testid="secondary-params-toggle"]').click();
  const fluxQualityMin = await page.locator('[data-testid="secondary-params-body"]').evaluate((body) => {
    const fields = Array.from(body.querySelectorAll(".param-field"));
    const qField = fields.find((f) => f.textContent.includes("图像压缩质量"));
    const inputs = Array.from(qField.querySelectorAll("input"));
    return inputs.map((inp) => ({ type: inp.type, min: inp.min, max: inp.max }));
  });
  assert.deepEqual(fluxQualityMin, [
    { type: "number", min: "1", max: "100" },
    { type: "range", min: "1", max: "100" },
  ]);

  await page.getByRole("button", { name: "API 文档", exact: true }).click();
  const qualityDoc = page.locator(".doc-table tr").filter({ has: page.getByText("output_quality", { exact: true }) });
  assert.match(await qualityDoc.innerText(), /1\.\.100/);

  // 3) MiniMax-H3 次要参数支持 sync 同步等待开关
  await page.goto("http://gateway.test/models/minimax_h3");
  await page.locator('[data-testid="secondary-params-toggle"]').click();
  await page.locator('[data-testid="secondary-params-body"]').getByText("同步阻塞等待响应").waitFor({ state: "visible" });
});

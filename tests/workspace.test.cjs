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

test("All 6 workspaces strictly follow top ResultViewport + bottom ComposerDock, in-place Stop · 38%, URL popover 0px shift, and unclipped secondary params", async (t) => {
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

  for (const id of MODEL_IDS) {
    await page.goto(`http://gateway.test/models/${id}`);
    await page.locator('[data-testid="workspace-topbar"]').waitFor();

    // 1. 核验全部 6 个模型均为统一的「上方 ResultViewport + 下方吸底 ComposerDock」骨架且外层 0 溢出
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
        dockTop: dock.top,
        dockBottom: dock.bottom,
        dockHeight: Math.round(dock.height),
        noArrows: buttons.every((txt) => !/[→←↑↓▶▼▾▸◄►]/.test(txt)),
      };
    });
    assert.equal(layoutGeometry.scrollHeight, layoutGeometry.innerHeight, `${id} 外层视口存在乱滚溢出`);
    assert.equal(layoutGeometry.fileInputs, 0, `${id} 存在原生 file input`);
    assert.ok(layoutGeometry.vpBottom <= layoutGeometry.dockTop + 1, `${id} 必须严格遵循上结果视窗 + 下吸底输入坞`);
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

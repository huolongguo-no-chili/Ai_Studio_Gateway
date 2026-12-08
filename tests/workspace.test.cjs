// Vue 3 + Vite 构建产物端到端浏览器布局几何与交互契约验收测试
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
    apiCalls: [],
    tasksTotal: 45,
  };
}

async function openVueApp(t, state, startPath = "/") {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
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
          json: { tasks: [], count: 0, total: 0, page: 1, page_size: 20, next_cursor: null },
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

    // 托管 frontend/dist 静态文件与 SPA History 回退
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

test("100dvh viewport lock, zero native file inputs, and 0px card shift across resource states", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/");
  await page.locator('[data-testid="overview-models-grid"] .model-card').first().waitFor();

  // 1. 断言外层视口 100dvh 锁定零溢出、零原生 <input type="file">
  const outerMetrics = await page.evaluate(() => ({
    scrollHeight: document.scrollingElement.scrollHeight,
    innerHeight: window.innerHeight,
    fileInputs: document.querySelectorAll('input[type="file"]').length,
  }));
  assert.equal(outerMetrics.scrollHeight, outerMetrics.innerHeight);
  assert.equal(outerMetrics.fileInputs, 0);

  // 记录 6 张模型卡片初始几何尺寸
  const measureCards = async () =>
    page.locator('[data-testid="overview-models-grid"] .model-card').evaluateAll((els) =>
      els.map((el) => {
        const r = el.getBoundingClientRect();
        return { id: el.getAttribute("data-model-id"), w: Math.round(r.width), h: Math.round(r.height) };
      }),
    );

  const baselineBoxes = await measureCards();
  assert.equal(baselineBoxes.length, 6);

  // 2. 点击「重新扫描云盘」：卡片尺寸必须 0px 变形
  await page.locator('[data-testid="rescan-drive-btn"]').click();
  assert.deepEqual(await measureCards(), baselineBoxes);

  // 3. 模拟 minimax_h3 进入「磁盘拉取 42%」：胶囊必须锁定 disabled（禁止中途取消），卡片 0px 变形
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
  const h3DiskBtn = page.locator('.model-card[data-model-id="minimax_h3"] .slot-disk');
  await assert.doesNotReject(() => h3DiskBtn.filter({ hasText: "拉取 42%" }).waitFor());
  assert.equal(await h3DiskBtn.isDisabled(), true, "拉取进行中必须锁定按钮，禁止中途取消");
  assert.deepEqual(await measureCards(), baselineBoxes, "拉取进度展示期间卡片高度宽度必须 0px 偏移");

  // 4. 模拟落盘完成：绿色「已落盘」，鼠标悬浮平滑切换为红色「删除缓存」，点击触发 /disk/clear
  delete state.health.disk_ops.minimax_h3;
  state.models.minimax_h3.local_disk_ready = true;
  state.models.minimax_h3.local_cached_gb = 12.4;
  await page.locator('[data-testid="rescan-drive-btn"]').click();
  await h3DiskBtn.filter({ hasText: "已落盘" }).waitFor();
  await h3DiskBtn.hover();
  await h3DiskBtn.filter({ hasText: "删除缓存" }).waitFor();
  assert.deepEqual(await measureCards(), baselineBoxes, "悬浮切换删除缓存期间卡片 0px 偏移");
  await h3DiskBtn.click();
  assert.ok(
    state.apiCalls.some((c) => c.path === "/api/v1/system/disk/clear" && c.body.model === "minimax_h3"),
  );
});

test("all 6 unified model workspaces lock 100dvh and render 100% of secondary parameters without clipping", async (t) => {
  const state = buildDefaultState();
  for (const id of MODEL_IDS) {
    state.models[id].local_disk_ready = true;
    state.models[id].in_ram = true;
    state.models[id].in_vram = true;
  }
  const page = await openVueApp(t, state, "/models/minimax_h3");

  for (const id of MODEL_IDS) {
    await page.goto(`http://gateway.test/models/${id}`);
    await page.locator('[data-testid="workspace-topbar"]').waitFor();

    // 校验 100dvh 外层锁定零滚动且零原生 file input
    const viewportCheck = await page.evaluate(() => ({
      scrollHeight: document.scrollingElement.scrollHeight,
      innerHeight: window.innerHeight,
      fileInputs: document.querySelectorAll('input[type="file"]').length,
    }));
    assert.equal(viewportCheck.scrollHeight, viewportCheck.innerHeight, `${id} 外层视口存在溢出滚动`);
    assert.equal(viewportCheck.fileInputs, 0, `${id} 存在原生 file input`);

    // 校验顶栏高度在资源操作前后稳定为 60px
    const topbarBox = await page.locator('[data-testid="workspace-topbar"]').boundingBox();
    assert.equal(Math.round(topbarBox.height), 60, `${id} 工作台顶栏高度应严格固定为 60px`);

    // 展开「次要参数」，并滚动到底部，确认最后一个控件完全可见且未被裁剪
    const toggle = page.locator('[data-testid="secondary-params-toggle"]');
    await toggle.click();
    const body = page.locator('[data-testid="secondary-params-body"]');
    await body.waitFor({ state: "visible" });

    const clipAudit = await page.evaluate(() => {
      const scroller = document.querySelector('[data-testid="settings-scroll"]');
      const accBody = document.querySelector('[data-testid="secondary-params-body"]');
      scroller.scrollTop = scroller.scrollHeight;
      const scrollerRect = scroller.getBoundingClientRect();
      const children = Array.from(accBody.querySelectorAll(".param-field, .switch-row"));
      const last = children[children.length - 1];
      const lastRect = last.getBoundingClientRect();
      const accStyle = window.getComputedStyle(accBody);
      return {
        fieldCount: children.length,
        accOverflow: accStyle.overflow,
        lastHeight: lastRect.height,
        fullyReachableAtBottom: lastRect.bottom <= scrollerRect.bottom + 2 && lastRect.top >= scrollerRect.top,
      };
    });

    assert.ok(clipAudit.fieldCount >= 1, `${id} 次要参数未渲染控件`);
    assert.notEqual(clipAudit.accOverflow, "hidden", `${id} 次要参数容器不应设置 overflow: hidden`);
    assert.ok(clipAudit.lastHeight > 20, `${id} 次要参数末项被压缩`);
    assert.equal(clipAudit.fullyReachableAtBottom, true, `${id} 次要参数滚到底部后末项仍显示不全`);
  }
});

test("tasks center pagination, detail modal, ephemeral media notice, and XSS-safe JSON block", async (t) => {
  const state = buildDefaultState();
  const page = await openVueApp(t, state, "/tasks");
  await page.locator('[data-testid="tasks-table"]').waitFor();

  // 验证分页信息与翻页请求
  const pageText = await page.locator('[data-testid="tasks-pagination"]').innerText();
  assert.match(pageText, /共 45 条持久化任务/);
  await page.getByRole("button", { name: "下一页" }).click();
  assert.ok(state.apiCalls.some((c) => c.path === "/api/v1/tasks" && c.query.includes("page=2")));

  // 打开任务详情弹窗：验证临时媒体已释放提示、规范 .md-code-block 高亮与 XSS 安全防护
  await page.locator('[data-testid="open-task-detail-btn"]').first().click();
  const modal = page.locator('[data-testid="task-detail-modal"]');
  await modal.waitFor({ state: "visible" });
  assert.match(await modal.innerText(), /临时媒体会话已释放/);

  const codeBlocks = await modal.locator(".md-code-block").count();
  assert.ok(codeBlocks >= 3, "请求参数、结构化结果与显存快照均须使用 .md-code-block 渲染");

  const xssTriggered = await page.evaluate(() => Boolean(window.__xss));
  assert.equal(xssTriggered, false, "JSON 代码框必须转义脚本标签防止 XSS");

  // 按 Esc 关闭弹窗
  await page.keyboard.press("Escape");
  await modal.waitFor({ state: "hidden" });
});

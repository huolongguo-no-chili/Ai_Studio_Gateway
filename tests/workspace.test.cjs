// Test-only prerequisites: playwright-core and its Chromium (npx playwright-core install chromium).
// Run with node --test tests/workspace.test.cjs. All HTTP requests are intercepted locally.
const assert = require("node:assert/strict");
const path = require("node:path");
const { after, before, test } = require("node:test");
const { chromium } = require("playwright-core");

const assets = path.resolve(__dirname, "../app/static");
const endpoints = {
  minimax_h3: "/api/v1/minimax-h3/generations",
  flux3_klein: "/api/v1/flux3-klein/generations",
  hy_mt3: "/api/v1/hy-mt3/translations",
  qwen3_asr: "/api/v1/qwen3-asr/transcriptions",
  qwen3_aligner: "/api/v1/qwen3-aligner/alignments",
  bs_roformer: "/api/v1/bs-roformer/separations",
};
let browser;
before(async () => { browser = await chromium.launch(); });
after(async () => { await browser?.close(); });

async function openConsole(t, handleApi, health = {}, models = {}, activeTasks = () => []) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  t.after(async () => { await context.close(); assert.deepEqual(errors, []); });
  page.setDefaultTimeout(5000);
  await page.context().route("**/*", route => {
    const url = new URL(route.request().url());
    if (url.hostname !== "gateway.test") return route.abort();
    if (url.pathname === "/api/v1/system/health") {
      return route.fulfill({ json: { status: "ok", ram_models: [], vram_models: [], ...health } });
    }
    if (url.pathname === "/api/v1/system/models") {
      const items = Object.keys(endpoints).map(id => ({
        id, in_vram: true, drive_ready: true, local_disk_ready: true, needs_disk_sync: true, ...models[id],
      }));
      return route.fulfill({ json: { models: items } });
    }
    if (url.pathname === "/api/v1/tasks" && url.searchParams.get("active")==="true") return route.fulfill({json:{tasks:activeTasks(),next_cursor:null}});
    if (url.pathname.startsWith("/api/")) return handleApi(route, url.pathname);
    if (url.pathname === "/") return route.fulfill({ path: path.join(assets, "index.html") });
    if (url.pathname.startsWith("/assets/")) {
      return route.fulfill({ path: path.join(assets, url.pathname.slice("/assets/".length)) });
    }
    return route.fulfill({ status: 404 });
  });
  await page.goto("http://gateway.test/");
  await page.locator('[data-open-model="minimax_h3"]').waitFor();
  return page;
}

async function fillWorkspace(page, model) {
  await page.locator(`[data-route="${model}"]`).click();
  if (model === "minimax_h3" || model === "flux3_klein") {
    await page.locator('[data-bind="prompt"]').fill("Fixture prompt");
  } else if (model === "hy_mt3") {
    await page.locator('[data-bind="text"]').fill("Fixture text");
  } else if (model === "bs_roformer") {
    await page.locator('[data-media-file="audio"]').setInputFiles({
      name: "fixture.wav", mimeType: "audio/wav", buffer: Buffer.from("fixture"),
    });
  } else {
    await page.locator('[data-media-mode="audio:url"]').click();
    await page.locator('[data-media-url="audio"]').fill("https://example.invalid/fixture.wav");
    if (model === "qwen3_aligner") await page.locator('[data-bind="text"]').fill("Fixture words");
  }
}

for (const [model, endpoint] of Object.entries(endpoints)) {
  test(`${model}: one accepted submission from click plus shortcut, then a retryable failure`, async t => {
    let posts = 0;
    const keys = [];
    const task = { task_id: "fixture", model, status: "queued", timeline: [] };
    const page = await openConsole(t, (route, pathname) => {
      if (pathname === endpoint && route.request().method() === "POST") {
        posts++;
        keys.push(route.request().headers()["idempotency-key"]);
        if (posts === 1) return route.fulfill({ status: 409, json: { error: { code: "not_ready", message: "fixture conflict" } } });
        if (posts === 2) return route.abort("connectionreset");
        return route.fulfill({ status: 202, json: task });
      }
      if (pathname === "/api/v1/tasks/fixture") {
        return route.fulfill({ json: { ...task, status: "failed", error: { code: "fixture", message: "Fixture failed" } } });
      }
      return route.fulfill({ status: 404 });
    }, { busy: true, active_model: model, busy_detail: "UNRELATED JOB", busy_progress_pct: 99 });

    await fillWorkspace(page, model);
    for (const message of [/fixture conflict/, /fetch/i]) {
      await page.locator("#btnRunModel").click();
      await page.locator("#wsResultRoot .err-banner").filter({ hasText: message }).waitFor();
      assert.ok(await page.locator("#btnRunModel").isEnabled());
    }
    await page.locator("#btnRunModel").click();
    await page.keyboard.press("Control+Enter");
    await page.locator("#btnCancelLiveTask").waitFor();
    assert.ok(await page.locator("#btnRunModel").isDisabled());
    assert.doesNotMatch(await page.locator("[data-live-stage]").innerText(), /UNRELATED JOB/);
    await page.locator("#wsResultRoot .err-banner").waitFor();
    assert.equal(posts, 3);
    assert.ok(await page.locator("#btnRunModel").isEnabled());
    await page.locator("#btnRunModel").click();
    await page.locator("#btnCancelLiveTask").waitFor();
    assert.equal(posts, 4);
    assert.ok(keys.every(Boolean));
    assert.notEqual(keys[0], keys[1]);
    assert.equal(keys[1], keys[2]);
    assert.notEqual(keys[2], keys[3]);
  });
}

test("pre-submit rendering, HTTP, and network errors leave the button usable", async t => {
  let posts = 0;
  const page = await openConsole(t, route => {
    posts++;
    if (posts === 1) return route.fulfill({ status: 409, json: { error: { code: "not_ready", message: "fixture conflict" } } });
    if (posts === 2) return route.abort("connectionreset");
    return route.fulfill({ status: 202, json: { task_id: "ok", model: "hy_mt3", status: "succeeded", result: { translated_text: "fixture translation" } } });
  });
  await fillWorkspace(page, "hy_mt3");
  await page.evaluate(() => {
    const tokens = document.querySelector("#pane-result").classList;
    tokens.toggle = function () {
      delete tokens.toggle;
      throw new Error("fixture render error");
    };
  });
  for (const [pattern, expected] of [[/fixture render error/, 0], [/fixture conflict/, 1], [/fetch/i, 2]]) {
    await page.locator("#btnRunModel").click();
    await page.locator("#wsResultRoot .err-banner").filter({ hasText: pattern }).waitFor();
    assert.ok(await page.locator("#btnRunModel").isEnabled());
    assert.equal(posts, expected);
  }
  await page.locator("#btnRunModel").click();
  await page.getByText("fixture translation", { exact: true }).waitFor();
  assert.ok(await page.locator("#btnRunModel").isEnabled());
  assert.equal(posts, 3);
});

test("polling recovers by task ID and completing a background job leaves the current button locked", async t => {
  const first = { task_id: "first", model: "hy_mt3", status: "queued" };
  const second = { task_id: "second", model: "flux3_klein", status: "queued" };
  let firstPolls = 0;
  let finishFirst = false;
  const page = await openConsole(t, (route, pathname) => {
    if (pathname === endpoints.hy_mt3) return route.fulfill({ status: 202, json: first });
    if (pathname === endpoints.flux3_klein) return route.fulfill({ status: 202, json: second });
    if (pathname === "/api/v1/tasks/second") return route.fulfill({ json: second });
    if (pathname === "/api/v1/tasks/first") {
      firstPolls++;
      if (firstPolls === 1) return route.abort("connectionreset");
      const data = finishFirst
        ? { ...first, status: "succeeded", result: { translated_text: "finished" } }
        : { ...first, status: "running", progress: { stage: "Fixture sampling", progress_pct: 37 } };
      return route.fulfill({ json: data });
    }
    return route.fulfill({ status: 404 });
  }, { busy: true, active_model: first.model, busy_detail: "UNRELATED JOB", busy_progress_pct: 99 });

  await fillWorkspace(page, first.model);
  await page.locator("#btnRunModel").click();
  const stage = page.locator("#wsResultRoot [data-live-stage]");
  await stage.filter({ hasText: "正在重试" }).waitFor();
  assert.ok(await page.locator("#btnRunModel").isDisabled());
  await stage.filter({ hasText: "Fixture sampling" }).waitFor();
  assert.equal(await page.locator("#wsResultRoot [data-live-pct]").innerText(), "37%");
  await page.locator("#btnOpenLiveTaskDetail").click();
  await page.locator("#taskModalBody [data-live-stage]").filter({ hasText: "Fixture sampling" }).waitFor();
  assert.equal(await page.locator("#taskModalBody [data-live-pct]").innerText(), "37%");
  await page.locator("#btnModalFootClose").click();

  await fillWorkspace(page, second.model);
  await page.locator("#btnRunModel").click();
  await page.locator("#btnCancelLiveTask").waitFor();
  finishFirst = true;
  await page.locator("#toastContainer .toast").filter({ hasText: "执行完成" }).waitFor();
  assert.ok(await page.locator("#btnRunModel").isDisabled());
  assert.doesNotMatch(await stage.innerText(), /Fixture sampling|UNRELATED JOB/);
});

test("failed disk sync shows one error and offers both retry and clear", async t => {
  const model = "hy_mt3";
  const actions = [];
  const page = await openConsole(t, (route, pathname) => {
    actions.push([pathname, route.request().postDataJSON().model]);
    return route.fulfill({ json: {} });
  }, { disk_ops: { [model]: { status: "failed", error: "fixture disk error" } } },
  { [model]: { in_vram: false, local_disk_ready: false } });
  const card = page.locator(".model-card").filter({ has: page.locator(`[data-open-model="${model}"]`) });
  assert.equal(await card.locator(".stage-progress-box.error").count(), 1);
  await card.locator("[data-sync-disk]").click();
  await fillWorkspace(page, model);
  await page.locator("#wsProgressBanner .error").waitFor();
  const controls = page.locator("#wsResourceControls");
  assert.ok(await controls.locator("[data-sync-disk]").isEnabled());
  await controls.locator("[data-clear-disk]").click();
  await page.waitForLoadState("networkidle");
  assert.deepEqual(actions, [["/api/v1/system/disk/sync", model], ["/api/v1/system/disk/clear", model]]);
});

test("reload restores both active tasks for one model and cancels only the selected task", async t => {
  const mid="hy_mt3";
  const now=Date.now()/1000;
  const entries=[{model:mid,task_id:"running-one",status:"running",created_at:now-2,seq:1},
                 {model:mid,task_id:"queued-two",status:"queued",created_at:now-1,seq:1}];
  const stops=[];
  const page=await openConsole(t,(route,pathname)=>{
    const entry=entries.find(item=>pathname.includes("/"+item.task_id));
    if (!entry) return route.fulfill({status:404});
    if (pathname.endsWith("/cancel")) {
      stops.push(entry.task_id);
      entry.status="cancelled";
      entry.seq++;
    }
    return route.fulfill({json:entry});
  },{},{},()=>entries.filter(e=>e.status!=="cancelled"));
  for (let i=0;i<2;i++) {
    if (i) await page.reload();
    await page.locator('[data-route="hy_mt3"]').click();
    await page.getByLabel("选择工作台任务").waitFor();
    assert.equal(await page.getByLabel("选择工作台任务").inputValue(),"running-one");
  }
  await page.getByLabel("选择工作台任务").selectOption("queued-two");
  await page.locator("#btnCancelLiveTask").click();
  await page.waitForFunction(()=>document.querySelector("#workspaceTaskChoice").hidden);
  assert.deepEqual(stops,["queued-two"]);
  assert.ok(await page.locator("#btnCancelLiveTask").isVisible());
});

test("an origin-scoped key survives reload and follows edits in another tab", async t => {
  const page = await openConsole(t, route => route.fulfill({json:{tasks:[]}}), {}, {
    flux3_klein:{device_detail:"cuda:auto_offload"},
    minimax_h3:{device_detail:"comfyui:managed_vram"},
  });
  const key = "local-fixture-secret";
  const box = page.locator("#apiKeyInput");
  await box.fill(key);
  await page.reload();
  assert.equal(await box.inputValue(), key);
  await page.getByText("受管显存（按需迁移）", {exact:true}).first().waitFor();
  assert.equal(await page.getByText("受管显存（按需迁移）", {exact:true}).count(), 2);
  const other = await page.context().newPage();
  try {
    const requests = [];
    other.on("request", r => { if (r.url().includes("/api/")) requests.push(r); });
    await other.goto("http://gateway.test/");
    assert.equal(await other.locator("#apiKeyInput").inputValue(), key);
    const active = requests.find(r => r.url().endsWith("/api/v1/tasks?active=true"));
    assert.equal(active.headers()["x-api-key"], key);
    assert.ok(requests.every(r => !r.url().includes(key) && !r.url().includes("/system/session")));
    await page.route(/\/api\/v1\/system\/(health|models)(\?|$)/, r =>
      r.fulfill({status:401, json:{error:{message:"unauthorized"}}})
    );
    await other.locator("#apiKeyInput").fill("");
    await page.waitForFunction(() => document.getElementById("apiKeyInput").value === "");
    await page.waitForFunction(() => !document.getElementById("overviewModelsGrid").textContent.includes("受管显存"));
    await page.reload();
    assert.equal(await box.inputValue(), "");
  } finally {
    await other.close();
  }
});

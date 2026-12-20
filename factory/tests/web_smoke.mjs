// Optional browser check. See docs/desktop.md for the isolated Playwright install.
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
const { chromium } = await import(
  process.env.SIESTA_PLAYWRIGHT_MODULE ||
    "../../.runtime/browser-check/node_modules/playwright/index.mjs"
);

const root = fileURLToPath(new URL("../../", import.meta.url));
const server = spawn(
  process.env.PYTHON || "python3",
  ["-u", "factory/tests/web_fixture.py"],
  {
    cwd: root,
    env: { ...process.env, PYTHONPATH: `${root}/factory` },
    stdio: ["ignore", "pipe", "inherit"],
  },
);
let browser;
const errors = [];
const output = `${root}/.runtime/desktop-check`;
try {
  const url = await new Promise((resolve, reject) => {
    let text = "";
    const timeout = setTimeout(
      () => reject(new Error("Fixture startup timed out")),
      10000,
    );
    server.once("error", reject);
    server.once("exit", (code) => {
      clearTimeout(timeout);
      reject(new Error(`Fixture exited: ${code}`));
    });
    server.stdout.on("data", (chunk) => {
      text += chunk.toString();
      const match = text.match(/http:\/\/127\.0\.0\.1:\d+/);
      if (match) {
        clearTimeout(timeout);
        resolve(match[0]);
      }
    });
  });
  browser = await chromium.launch({ headless: true });
  const page = await browser.newPage({
    viewport: { width: 1440, height: 1000 },
  });
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  await page.goto(url);
  await page.waitForFunction(
    () => document.querySelector("#connection").textContent === "CONNECTED",
  );
  await page.locator('.menubar [data-view="knowledge"]').click();
  await page.locator("#knowledge-note-title").fill("Audience");
  await page.locator("#knowledge-note-text").fill("Readers who use a phone");
  await page.locator("#knowledge-save").click();
  await page.waitForFunction(() =>
    document.querySelector("#knowledge-text").textContent.includes("Readers who use a phone"),
  );
  await page.locator("#knowledge-search").fill("Audience");
  await page.waitForFunction(() =>
    document.querySelector("#knowledge-count").textContent.includes("1 entries"),
  );
  await page.locator('.menubar [data-view="new"]').click();
  await mkdir(output, { recursive: true });
  await page.screenshot({ path: `${output}/desktop.png`, fullPage: true });
  await page.locator("#project-name").fill("My timer");
  await page.locator("#idea").fill("A small timer");
  await page.locator("#launch-button").click();
  await page.locator("#view-activity").waitFor({ state: "visible" });
  const firstRun = await (await page.request.get(`${url}/api/run`)).json();
  await page.locator("#game-start").click();
  await page.locator("#snake").press("ArrowUp");
  await page
    .getByRole("button", { name: "Minimize workspace", exact: true })
    .click();
  await page.locator("#notice").waitFor({ state: "visible" });
  assert.match(
    await page.locator("#notice-text").textContent(),
    /needs your answer/,
  );
  await page.locator("#notice-action").click();
  await page.locator("#reply-form").waitFor({ state: "visible" });
  await page.reload();
  await page.waitForFunction(() =>
    document
      .querySelector("#notice-text")
      .textContent.includes("needs your answer"),
  );
  const reloaded = await (await page.request.get(`${url}/api/run`)).json();
  assert.equal(
    reloaded.id,
    firstRun.id,
    "refresh must not create another process",
  );
  await page.locator("#notice-action").click();
  await page.locator("#reply").fill("Seconds");
  await page.locator("#reply").press("ArrowLeft");
  assert.equal(await page.locator("#reply").inputValue(), "Seconds");
  await page.locator("#reply-form button").click();
  await page.locator("#game-start").click();
  await page.locator("#snake").press("ArrowDown");
  await page.waitForFunction(
    () => document.querySelector("#run-status").textContent === "COMPLETE",
  );
  assert.match(
    await page.locator("#notice-text").textContent(),
    /ready to inspect/,
  );
  await page.locator("#result-button").click();
  await page.waitForFunction(() =>
    document
      .querySelector("#document-content")
      .textContent.includes("Count seconds"),
  );
  assert.equal(await page.locator("#project-title").textContent(), "My timer");
  assert.equal(
    await page.locator("#document-content img").count(),
    0,
    "documents render as text",
  );
  await page
    .locator("#document-tabs button")
    .filter({ hasText: "requirements.md" })
    .click();
  await page.waitForFunction(() =>
    document
      .querySelector("#document-content")
      .textContent.includes("test_seconds"),
  );
  await page.screenshot({ path: `${output}/evidence.png`, fullPage: true });
  await page.locator("#resume-button").click();
  await page.locator("#view-activity").waitFor({ state: "visible" });
  const resumed = await (await page.request.get(`${url}/api/run`)).json();
  assert.notEqual(resumed.id, firstRun.id);
  await page.waitForFunction(
    () => document.querySelector("#run-status").textContent === "COMPLETE",
  );
  assert.match(
    await page.locator("#console").textContent(),
    /without another interview/,
  );
  await page.locator('.menubar [data-view="projects"]').click();
  await page.locator("#edit-project-button").click();
  await page.locator("#project-name-edit").fill("Renamed timer");
  await page.locator("#project-name-form button[type=submit]").click();
  await page.waitForFunction(() => document.querySelector("#project-title").textContent === "Renamed timer");
  page.once("dialog", (dialog) => dialog.accept());
  await page.locator("#delete-project-button").click();
  await page.waitForFunction(() => document.querySelector("#project-detail").hidden);
  await page.locator('.menubar [data-view="new"]').click();
  await page.locator("#project-name").fill("Stop test");
  await page.locator("#idea").fill("Another timer");
  await page.locator("#launch-button").click();
  await page.locator("#stop-button").waitFor({ state: "visible" });
  await page.locator("#stop-button").click();
  await page.waitForFunction(() => document.querySelector("#run-status").textContent === "STOPPED");
  await page.setViewportSize({ width: 390, height: 844 });
  await page.locator('.menubar [data-view="knowledge"]').click();
  await page.screenshot({ path: `${output}/knowledge-mobile.png`, fullPage: true });
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
  await page.locator('.menubar [data-view="new"]').click();
  await page.screenshot({ path: `${output}/mobile.png`, fullPage: true });
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
    false,
  );
  await page.locator('.desktop-shortcuts [data-open="snake-window"]').click();
  await page.locator("#game-restart").click();
  await page.locator("#snake").press("Space");
  assert.equal(await page.locator("#snake-status").textContent(), "Paused");
  await page.locator("#game-start").click();
  await page.locator('[data-direction="up"]').click();
  assert.match(await page.locator("#snake-status").textContent(), /Playing/);
  await page.locator("#game-pause").click();
  await page
    .getByRole("button", { name: "Minimize Snake", exact: true })
    .click();
  assert.equal(await page.locator("#snake-window").isVisible(), false);
  await page.locator('.taskbar [data-open="snake-window"]').click();
  assert.equal(await page.locator("#snake-window").isVisible(), true);
  const modelCatalog = {
    models: [
      { id: "local-test:latest", origin: "local", installed: true, pi_registered: true,
        validated: true, validation: { status: "compatible", text: true, tools: true } },
      { id: "cloud-test:cloud", origin: "cloud", installed: true, pi_registered: true,
        validated: false, validation: { status: "text_only", text: true, tools: null } },
      { id: "unprepared-test:latest", origin: "local", installed: false, pi_registered: true },
      { id: "stale-test:latest", origin: "local", installed: true, pi_registered: true,
        validated: false, validation: { status: "stale" } },
      { id: "failed-test:latest", origin: "local", installed: true, pi_registered: true,
        validated: false, validation: { status: "incompatible" } },
      { id: "direct-cloud-test", origin: "cloud", installed: false, available: true,
        pi_registered: true, preparation: null, validation: { status: "unchecked" } },
      { id: "unknown-revision:latest", origin: "local", installed: true, available: true,
        pi_registered: true, preparation: "Model installation identity is unavailable" },
    ],
    phases: ["interview", "specification", "planning", "design_review", "design_repair",
             "implementation", "review", "verification"],
    agents: ["planner", "worker", "consultant", "quality-reviewer"],
    agent_roles: { planner: "planner", worker: "worker", consultant: "consultant",
                   "quality-reviewer": "consultant" },
    role_defaults: {
      planner: { model: "cloud-test:cloud", provider: "ollama" },
      worker: { model: "local-test:latest", provider: "ollama" },
      consultant: { model: "cloud-test:cloud", provider: "ollama" },
    },
  };
  const browserModels = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  browserModels.on("pageerror", (error) => errors.push(error.message));
  const launches = [];
  let modelRun = null;
  await browserModels.route("**/api/models", (route) => route.fulfill({ json: modelCatalog }));
  await browserModels.route("**/api/run", (route) => {
    if (route.request().method() === "GET")
      return modelRun ? route.fulfill({ json: modelRun }) : route.continue();
    launches.push(route.request().postDataJSON());
    if (launches.length === 1)
      return route.fulfill({ status: 400, json: { error: "Selected model needs Pi/Ollama preparation" } });
    modelRun = { id: "model-check", status: "running", idea: "Model check",
      phase: "4", elapsed: 0, output: "Starting", project: "model-check",
      agent: "quality-reviewer", model: "local-test:latest", model_phase: "review",
      tokens: null, cost: null,
      review: { policy: "deep", status: "reviewing", round: 2,
        budget: { calls_used: 3, call_limit: 40, active_seconds: 180,
          active_seconds_limit: 7200 },
        findings: [{ id: "F1", target: "R1 / app.py" }] } };
    return route.fulfill({ json: modelRun });
  });
  await browserModels.goto(url);
  await browserModels.locator('#new-model-picker select[data-phase="interview"]').waitFor();
  assert.match(await browserModels.locator('#new-model-picker select[data-phase="interview"]').textContent(),
               /Local.*local-test:latest.*Cloud.*cloud-test:cloud/s);
  assert.equal(await browserModels.locator('#new-model-picker select[data-phase="interview"] option[value="unprepared-test:latest"]').evaluate((node) => node.disabled), true);
  const choices = browserModels.locator('#new-model-picker select[data-phase="interview"]');
  assert.match(await choices.locator('option[value="local-test:latest"]').textContent(), /text and write checked/i);
  assert.match(await choices.locator('option[value="cloud-test:cloud"]').textContent(), /text only/i);
  assert.match(await choices.locator('option[value="stale-test:latest"]').textContent(), /recheck needed/i);
  assert.match(await choices.locator('option[value="failed-test:latest"]').textContent(), /check failed/i);
  assert.equal(await choices.locator('option[value="direct-cloud-test"]').evaluate((node) => node.disabled), false);
  assert.match(await choices.locator('option[value="direct-cloud-test"]').textContent(), /Cloud.*not checked/);
  assert.equal(await choices.locator('option[value="unknown-revision:latest"]').evaluate((node) => node.disabled), true);
  await browserModels.locator("#project-name").fill("Routing test");
  await browserModels.locator("#idea").fill("A small model routing test");
  await browserModels.locator('#new-model-picker select[data-phase="interview"]').selectOption("local-test:latest");
  await browserModels.locator('#new-model-picker select[data-phase="planning"]').selectOption("cloud-test:cloud");
  const designRoute = browserModels.locator('#new-model-picker select[data-phase="design_review"]');
  assert.equal(await designRoute.isVisible(), true);
  assert.equal(await designRoute.locator('option[value=""]').textContent(), "Inherited · cloud-test:cloud");
  await browserModels.locator("#new-model-picker details").last().evaluate((node) => { node.open = true; });
  await browserModels.getByRole("button", { name: "Add agent route" }).click();
  const agentRoute = browserModels.locator("#new-model-picker .agent-route-row");
  const inherited = agentRoute.locator('.model-route option[value=""]');
  assert.equal(await inherited.textContent(), "Inherited · local-test:latest");
  await agentRoute.locator(".agent-phase").selectOption("review");
  assert.equal(await inherited.textContent(), "Inherited · cloud-test:cloud");
  await agentRoute.locator(".agent-id").selectOption("worker");
  assert.equal(await inherited.textContent(), "Inherited · local-test:latest");
  await agentRoute.locator(".agent-id").selectOption("quality-reviewer");
  assert.equal(await inherited.textContent(), "Inherited · cloud-test:cloud");
  const reviewRoute = browserModels.locator('#new-model-picker select[data-phase="review"]');
  await reviewRoute.selectOption("local-test:latest");
  assert.equal(await inherited.textContent(), "Inherited · local-test:latest");
  assert.equal(await designRoute.inputValue(), "");
  await reviewRoute.selectOption("");
  assert.equal(await inherited.textContent(), "Inherited · cloud-test:cloud");
  await agentRoute.locator(".model-route").selectOption("local-test:latest");
  await browserModels.locator("#review-policy").selectOption("deep");
  await browserModels.screenshot({ path: `${output}/model-picker.png`, fullPage: true });
  await browserModels.locator("#launch-button").click();
  await browserModels.waitForFunction(() => document.querySelector("#launch-error").textContent.includes("needs Pi/Ollama preparation"));
  assert.equal(await agentRoute.locator(".model-route").inputValue(), "local-test:latest");
  assert.equal(await browserModels.locator("#launch-button").isDisabled(), false);
  await browserModels.locator("#launch-button").click();
  await browserModels.waitForFunction(() => document.querySelector("#view-activity").hidden === false);
  assert.equal(launches[0].name, "Routing test");
  assert.equal(launches[0].model_selection.phases.interview.model, "local-test:latest");
  assert.equal(launches[0].model_selection.phases.planning.model, "cloud-test:cloud");
  assert.equal(launches[0].model_selection.agents.review["quality-reviewer"].model, "local-test:latest");
  assert.deepEqual(launches[0], launches[1]);
  assert.equal(launches[0].review_policy, "deep");
  assert.equal(await browserModels.locator("#new-model-picker").evaluate((node) => node.disabled), true);
  assert.match(await browserModels.locator("#agent-status").textContent(), /quality-reviewer.*tokens unknown.*cost unknown/);
  assert.match(await browserModels.locator("#review-status").textContent(), /round 2.*3\/40 calls.*Blocking: F1/);
  modelRun = { ...modelRun, phase: "2b", status: "failed", returncode: 1,
    agent: "design-readiness-reviewer", model_phase: "design_review",
    review: { ...modelRun.review, status: "blocked", findings: [] } };
  await browserModels.waitForFunction(() => document.querySelector("#run-status").textContent === "FAILED");
  assert.match(await browserModels.locator("#run-hint").textContent(), /design-review.md/);
  await browserModels.close();

  const browserResume = await browser.newPage({ viewport: { width: 390, height: 844 } });
  browserResume.on("pageerror", (error) => errors.push(error.message));
  const resumes = [];
  await browserResume.route("**/api/models", (route) => route.fulfill({ json: modelCatalog }));
  const savedProject = {
    name: "saved-project", idea: "", resumable: true, checkpoint: "phase-2",
    verdict: "", stopped: true, stop_revision: "stop-one",
    documents: ["stop.md", "spec.md", ".siesta/design-review.md"], review_policy: "deep",
    design_block: { id: "design-failed", reason: "design_repair failed" },
    model_selection: { version: 1, role_defaults: modelCatalog.role_defaults,
      phases: { planning: { model: "cloud-test:cloud", provider: "ollama" } },
      agents: { review: { worker: { model: "cloud-test:cloud", provider: "ollama" } } } },
  };
  await browserResume.route("**/api/projects", (route) =>
    route.fulfill({ json: { projects: [savedProject] } }));
  await browserResume.route("**/api/project/resolve-stop", (route) => {
    assert.deepEqual(route.request().postDataJSON(), { project: "saved-project", revision: "stop-one" });
    savedProject.stopped = false;
    savedProject.stop_revision = null;
    savedProject.documents.shift();
    return route.fulfill({ json: savedProject });
  });
  await browserResume.route("**/api/document?*", (route) => {
    const name = new URL(route.request().url()).searchParams.get("name");
    return route.fulfill({ json: { content: name } });
  });
  await browserResume.route("**/api/run", (route) => {
    if (route.request().method() === "GET") return route.continue();
    resumes.push(route.request().postDataJSON());
    return route.fulfill({ json: { id: "resume-model-check", status: "running", idea: "A saved idea",
      phase: "3", elapsed: 0, output: "Starting", project: "saved-project" } });
  });
  await browserResume.goto(url);
  await browserResume.getByRole("button", { name: "Projects", exact: true }).first().click();
  await browserResume.locator(".project-card").click();
  await browserResume.waitForFunction(() => document.querySelector("#document-content").textContent === "stop.md");
  assert.equal(await browserResume.locator("#resume-button").isVisible(), false);
  browserResume.once("dialog", (dialog) => dialog.dismiss());
  await browserResume.locator("#resolve-stop-button").click();
  assert.equal(savedProject.stopped, true);
  assert.equal(resumes.length, 0);
  browserResume.once("dialog", (dialog) => dialog.accept());
  await browserResume.locator("#resolve-stop-button").click();
  await browserResume.waitForFunction(() =>
    document.querySelector("#document-content").textContent === ".siesta/design-review.md");
  await browserResume.locator('#resume-model-picker select[data-phase="planning"]').waitFor();
  assert.equal(await browserResume.locator("#resume-button").isEnabled(), true);
  await browserResume.locator("#change-model-button").click();
  assert.equal(await browserResume.evaluate(() => document.activeElement.dataset.phase), "design_repair");
  assert.equal(await browserResume.locator('#resume-model-picker select[data-phase="planning"]').inputValue(),
               "cloud-test:cloud");
  assert.match(await browserResume.locator("#saved-review-policy").textContent(), /deep/);
  const resumedInherited = browserResume.locator('#resume-model-picker .agent-route-row .model-route option[value=""]');
  assert.equal(await resumedInherited.textContent(), "Inherited · local-test:latest");
  await browserResume.locator('#resume-model-picker select[data-phase="review"]').selectOption("cloud-test:cloud");
  await browserResume.locator('#resume-model-picker select[data-phase="design_review"]').selectOption("local-test:latest");
  assert.equal(await resumedInherited.textContent(), "Inherited · cloud-test:cloud");
  await browserResume.locator('#resume-model-picker select[data-phase="implementation"]').selectOption("local-test:latest");
  await browserResume.locator("#apply-models-button").click();
  await browserResume.waitForFunction(() => document.querySelector("#view-activity").hidden === false);
  assert.equal(resumes[0].retry_design, "design-failed");
  assert.equal(resumes[0].model_selection.phases.implementation.model, "local-test:latest");
  assert.equal(resumes[0].model_selection.phases.planning.model, "cloud-test:cloud");
  assert.equal(resumes[0].model_selection.phases.review.model, "cloud-test:cloud");
  assert.equal(resumes[0].model_selection.phases.design_review.model, "local-test:latest");
  assert.equal(resumes[0].model_selection.agents.review.worker.model, "cloud-test:cloud");
  await browserResume.close();
  const recovery = await browser.newPage({ viewport: { width: 1280, height: 820 } });
  recovery.on("pageerror", (error) => errors.push(error.message));
  await recovery.goto(url);
  await recovery.waitForFunction(() => document.querySelector("#connection").textContent === "CONNECTED");
  for (const edit of [false, true]) {
    const idea = edit ? "Recover a tiny todo CLI plan" : "Recover a tiny todo CLI run";
    await recovery.locator('.menubar [data-view="new"]').click();
    await recovery.locator("#project-name").fill(idea);
    await recovery.locator("#idea").fill(idea);
    await recovery.locator("#auto").check();
    await recovery.locator("#launch-button").click();
    await recovery.waitForFunction(() => document.querySelector("#run-status").textContent === "FAILED");
    const failed = await (await recovery.request.get(`${url}/api/run`)).json();
    assert.equal(failed.phase, "2b", failed.output);
    assert.equal(failed.resume.checkpoint, "phase-2");
    assert.match(await recovery.locator("#retry-button").textContent(), /Retry design review/);
    if (!edit) {
      await recovery.screenshot({ path: `${output}/failed-review.png` });
      await recovery.locator("#retry-button").click();
    } else {
      await recovery.locator("#result-button").click();
      await recovery.locator("#edit-design-button").waitFor({ state: "visible" });
      assert.match(await recovery.locator("#project-state").textContent(), /review/i);
      await recovery.screenshot({ path: `${output}/blocked-project.png` });
      await recovery.setViewportSize({ width: 390, height: 844 });
      await recovery.reload();
      await recovery.locator('.menubar [data-view="projects"]').click();
      await recovery.locator(".project-card").filter({ hasText: idea }).click();
      assert.equal(await recovery.locator("#resume-button").isEnabled(), true);
      assert.match(await recovery.locator("#resume-button").textContent(), /Retry design review/);
      assert.equal(await recovery.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
      await recovery.screenshot({ path: `${output}/blocked-mobile.png` });
      await recovery.locator("#edit-design-button").click();
      const planEditor = recovery.locator("#design-plan");
      await planEditor.waitFor({ state: "visible" });
      const plan = await planEditor.inputValue();
      await planEditor.fill(plan.replace("Test strategy:", "Notes:"));
      await recovery.locator("#save-design-button").click();
      await recovery.waitForFunction(() => document.querySelector("#design-error").textContent.includes("test strategy"));
      assert.equal(await planEditor.inputValue(), plan.replace("Test strategy:", "Notes:"));
      const correction = "Assert greeting() returns hello.";
      await planEditor.fill(plan.replace("Assert the exact greeting.", correction));
      await recovery.screenshot({ path: `${output}/edit-mobile.png` });
      await recovery.locator("#save-design-button").click();
    }
    await recovery.waitForFunction(() => document.querySelector("#run-status").textContent === "COMPLETE");
    const resumed = await (await recovery.request.get(`${url}/api/run`)).json();
    assert.notEqual(resumed.id, failed.id);
    assert.equal(resumed.project, failed.project);
    assert.match(resumed.output, /Phase 0 already complete/);
    assert.match(resumed.output, /Phase 2 already complete/);
    assert.equal(resumed.resume.design_block, null);
    if (edit) {
      await recovery.locator("#result-button").click();
      await recovery.locator("#document-tabs button").filter({ hasText: "issues.md" }).click();
      await recovery.waitForFunction(() =>
        document.querySelector("#document-content").textContent.includes("Assert greeting() returns hello."));
    }
  }
  await recovery.close();
  assert.deepEqual(errors, []);
  console.log(
    "PASS: knowledge, named projects, edit/delete, stop, interview, model routes, retries, design edits, resume, Snake and mobile.",
  );
  console.log(`Screenshots: ${output}`);
} finally {
  if (browser) await browser.close();
  server.kill("SIGINT");
  if (server.exitCode === null) await once(server, "exit");
}

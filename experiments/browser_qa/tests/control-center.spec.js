const { test, expect } = require("@playwright/test");
const fs = require("node:fs");
const path = require("node:path");

const liveScript = fs.readFileSync(
  path.resolve(__dirname, "../../../dashboard/assets/control-center-live.js"),
  "utf8"
);
const hostileTitle = '<img src=x onerror=alert(1)>';

async function installSyntheticRoutes(page, { failSnapshot = false } = {}) {
  const mutationRequests = [];
  await page.route("**/assets/control-center-live.js", route =>
    route.fulfill({ status: 200, contentType: "application/javascript", body: liveScript })
  );
  await page.route("**/api/**", async route => {
    const request = route.request();
    const pathname = new URL(request.url()).pathname;
    if (request.method() !== "GET") {
      mutationRequests.push({ method: request.method(), pathname });
      return route.fulfill({ status: 403, contentType: "application/json", body: '{"error":"fixture is read-only"}' });
    }
    if (pathname === "/api/control-center") {
      if (failSnapshot) return route.fulfill({ status: 503, body: "synthetic unavailable" });
      return route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          project: "Synthetic AUREN QA",
          sessions: [
            { session_id: "QA-101", name: "Synthetic active session", status: "running", stage: "Fixture validation", progress: 25, intent: "Read-only synthetic task", owner: "Fixture", model: "Not routed", tests: "Not run" },
            { session_id: "QA-102", name: hostileTitle, status: "waiting", stage: "Fixture wait", progress: 40, intent: hostileTitle, owner: "Fixture", model: "Not routed", tests: "Not run" }
          ],
          learning_status: "available",
          learnings: [{ title: "Synthetic learning", source: "Fixture", confidence: "unreported", status: "not promoted", detail: "Fixture evidence only" }],
          models: { available: false, reason: "Synthetic fixture" }
        })
      });
    }
    if (pathname === "/api/sessions") {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
        counts: { active: 1, running: 1, waiting: 1, blocked: 0, completed: 0 },
        sessions: [{ session_id: "QA-LIVE-1", status: "running", stage: "Synthetic read-only" }],
        tasks: [], plan_runs: []
      }) });
    }
    if (pathname === "/api/observability") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"trace_count":0,"status_counts":{}}' });
    }
    if (pathname === "/api/health") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"status":"ok","readiness":"ready"}' });
    }
    if (pathname === "/api/approvals") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"status":"available","approvals":[]}' });
    }
    if (pathname === "/api/tasks") {
      return route.fulfill({ status: 200, contentType: "application/json", body: '{"status":"available","trigger_tasks":[],"controller_tasks":[]}' });
    }
    return route.fulfill({ status: 404, contentType: "application/json", body: '{"error":"unmapped synthetic endpoint"}' });
  });
  return mutationRequests;
}

test("read-only synthetic snapshot renders and escapes hostile text", async ({ page }) => {
  const pageErrors = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  const mutations = await installSyntheticRoutes(page);
  await page.goto("/control-center.html");
  await expect(page.locator("#connection")).toContainText("Connected · read-only snapshot");
  await expect(page.locator("#sessions article")).toHaveCount(2);
  await expect(page.locator("#sessions h3").nth(0)).toHaveText("Synthetic active session");
  await expect(page.locator("#sessions h3").nth(1)).toHaveText(hostileTitle);
  await expect(page.locator("#sessions img")).toHaveCount(0);
  await expect(page.locator("#auren-live-ops")).toBeVisible();
  await expect(page.locator("#auren-ops-approvals")).toContainText("No pending approval requests");
  expect(mutations).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test("filters, keyboard navigation, local planning card and mobile layout", async ({ page }) => {
  const mutations = await installSyntheticRoutes(page);
  await page.goto("/control-center.html");
  await expect(page.locator("#sessions article")).toHaveCount(2);
  await page.locator("#filter").selectOption("waiting");
  await expect(page.locator("#sessions article")).toHaveCount(1);
  await expect(page.locator("#sessions h3")).toHaveText(hostileTitle);
  await page.locator("#filter").selectOption("all");
  await expect(page.locator("#sessions article")).toHaveCount(2);

  const sessionsNav = page.locator('nav button[data-view="sessions"]');
  await sessionsNav.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#viewtitle")).toHaveText("Sessions");
  await expect(page.locator("#view-sessions")).toBeVisible();
  await page.locator("#allSessions button[data-session]").first().focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#allSessions .session").first().locator(".sessiondetail")).toBeVisible();
  const duplicateIds = await page.locator("[id]").evaluateAll(elements => {
    const counts = new Map();
    elements.forEach(element => counts.set(element.id, (counts.get(element.id) || 0) + 1));
    return [...counts.entries()].filter(([id, count]) => id && count > 1).map(([id]) => id);
  });
  expect(duplicateIds).toEqual([]);

  page.on("dialog", dialog => dialog.accept("Synthetic local planning card"));
  await page.locator("#newsession").click();
  await expect(page.locator("#allSessions")).toContainText("Synthetic local planning card");
  await expect(page.locator("#toast")).toContainText("no agent was started");

  const unnamedButtons = await page.locator("button").evaluateAll(buttons =>
    buttons.filter(button => !button.textContent.trim() && !button.getAttribute("aria-label")).length
  );
  expect(unnamedButtons).toBe(0);

  await page.setViewportSize({ width: 375, height: 812 });
  await expect(page.locator(".side")).toHaveCSS("display", "none");
  expect(mutations).toEqual([]);
});

test("API failure keeps the demo visible and reports disconnection", async ({ page }) => {
  await installSyntheticRoutes(page, { failSnapshot: true });
  await page.goto("/control-center.html");
  await expect(page.locator("#connection")).toContainText("Disconnected · last known view retained");
  await expect(page.locator("#sessions article")).toHaveCount(3);
  await expect(page.locator("#connectionnote")).toContainText("observation");
});

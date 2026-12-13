/*
 * Browser smoke test of the running app (API on :8000, Vite on :5173, dev sign-in, seeded data).
 *   node frontend/e2e/smoke.cjs            # writes screenshots to $SMOKE_OUT (default ./smoke-out)
 * For each role it visits every page at desktop and mobile widths and fails on: page errors, console errors,
 * API responses >= 500, horizontal overflow, or an empty main area. It also runs the actions that need no
 * model API key: filing an issue (and seeing the agent's failure reported, not hidden), the integrations check,
 * and the sandbox's baseline test run.
 */
const { chromium } = require("playwright");
const fs = require("fs");

const APP = process.env.SMOKE_APP ?? "http://localhost:5173";
const API = process.env.SMOKE_API ?? "http://localhost:8000/api/v1";
const OUT = process.env.SMOKE_OUT ?? "smoke-out";
const ROLES = { requester: "riya", engineer: "arjun", product_manager: "meera", admin: "sam" };
const PAGES = ["/app", "/app/new", "/app/issues", "/app/approvals", "/app/prds", "/app/conflicts", "/app/knowledge",
  "/app/sandbox", "/app/evals", "/app/audit", "/app/settings"];
const WIDTHS = { desktop: { width: 1280, height: 800 }, mobile: { width: 390, height: 844 } };
const failures = [];
const fail = (where, what) => { failures.push(`${where}: ${what}`); console.log(`  ✗ ${where}: ${what}`); };

async function token(user) {
  const r = await fetch(`${API}/auth/dev-login`, { method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ email: `${user}@demo.resolveiq.dev` }) });
  if (!r.ok) throw new Error(`dev login for ${user}: HTTP ${r.status}`);
  return (await r.json()).access_token;
}

async function visit(page, url, where) {
  await page.goto(APP + url, { waitUntil: "networkidle" });
  await page.waitForTimeout(300);
  const { overflow, mainText } = await page.evaluate(() => ({
    overflow: document.documentElement.scrollWidth - window.innerWidth,
    mainText: (document.querySelector("main")?.innerText ?? "").trim().length,
  }));
  if (overflow > 1) fail(where, `horizontal overflow of ${overflow}px`);
  if (!mainText) fail(where, "main area is empty");
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  let issueUrl = null;
  for (const [role, user] of Object.entries(ROLES)) {
    const t = await token(user);
    for (const [wname, viewport] of Object.entries(WIDTHS)) {
      const ctx = await browser.newContext({ viewport });
      await ctx.addInitScript((tok) => localStorage.setItem("riq-dev-token", tok), t);
      const page = await ctx.newPage();
      let here = "";
      page.on("pageerror", (e) => fail(here, `page error: ${e.message}`));
      page.on("console", (m) => { if (m.type() === "error" && !/status of 40[34]/.test(m.text())) fail(here, `console: ${m.text()}`); });
      page.on("response", (r) => { if (r.url().startsWith(API) && r.status() >= 500) fail(here, `HTTP ${r.status()} ${r.url()}`); });
      const pages = issueUrl ? [...PAGES, issueUrl, `${issueUrl}/timeline`] : PAGES;
      for (const url of pages) {
        here = `${role}@${wname} ${url}`;
        await visit(page, url, here);
        await page.screenshot({ path: `${OUT}/${role}-${wname}-${url.replace(/\W+/g, "_")}.png`, fullPage: false });
      }
      if (role === "requester" && wname === "desktop") {
        here = "requester files an issue";
        await page.goto(APP + "/app/new", { waitUntil: "networkidle" });
        await page.getByRole("textbox").first().fill("Smoke test: the reminders screen shows a blank list since this morning.");
        await page.getByRole("button", { name: /submit|send|raise|create|file/i }).first().click();
        await page.waitForURL(/\/app\/issues\/[0-9a-f-]+/, { timeout: 10000 });
        issueUrl = new URL(page.url()).pathname;
        await page.waitForTimeout(4000);
        await page.reload({ waitUntil: "networkidle" });
        const text = await page.locator("main").innerText();
        if (!/not configured|could not|failed|error|API key/i.test(text)) fail(here, "agent failure without a key is not shown to the user");
        await page.screenshot({ path: `${OUT}/requester-issue.png` });
      }
      if (role === "admin" && wname === "desktop") {
        here = "admin re-checks integrations";
        await page.goto(APP + "/app/settings", { waitUntil: "networkidle" });
        await page.getByRole("button", { name: "Check again" }).click();
        await page.getByText(/Checked .* by calling each service/).waitFor({ timeout: 15000 });
        for (const label of ["AI model", "GitHub pull requests", "Patch test runner", "Sign-in", "Database"]) {
          if (!(await page.getByText(label, { exact: true }).count())) fail(here, `missing ${label}`);
        }
      }
      if (role === "engineer" && wname === "desktop") {
        here = "engineer runs the sandbox baseline";
        await page.goto(APP + "/app/sandbox", { waitUntil: "networkidle" });
        await page.getByRole("tab", { name: "Tests" }).click();
        await page.getByRole("button", { name: /Run baseline tests/ }).click();
        await page.getByText(/passed|failed/i).first().waitFor({ timeout: 60000 });
        await page.screenshot({ path: `${OUT}/engineer-sandbox-run.png` });
      }
      await ctx.close();
    }
    console.log(`✓ ${role}: ${Object.keys(WIDTHS).length} widths × ${PAGES.length + (issueUrl ? 2 : 0)} pages`);
  }
  await browser.close();
  console.log(failures.length ? `\n${failures.length} problem(s)` : "\nno problems found");
  process.exit(failures.length ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(2); });

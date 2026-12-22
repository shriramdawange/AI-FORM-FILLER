// Full run with fake documents: OCR -> profile -> agent fills the practice portal -> approval.
// Needs: npm run build, and the OCR service on :8001. A stand-in replaces the local model.
import { spawn } from "node:child_process";
import { readFile, rm } from "node:fs/promises";
import { createServer } from "node:http";
import assert from "node:assert/strict";
import { chromium } from "playwright";

// What the stand-in "understands" from each unfamiliar label.
const ALIASES = [[/printed on your ID/, "fullName"], [/Born on/, "dob"], [/family earn/, "annualIncome"], [/call you/, "mobile"], [/currently study/, "collegeName"]];
const model = createServer((req, res) => {
  res.setHeader("Content-Type", "application/json");
  if (req.url.endsWith("/models")) return res.end(JSON.stringify({ data: [{ id: "qwen-stand-in" }] }));
  let body = "";
  req.on("data", (c) => (body += c));
  req.on("end", () => {
    const prompt = JSON.parse(body).messages[1].content;
    const reply = prompt.includes("<document>") ? {} :
      Object.fromEntries([...prompt.matchAll(/"fieldId":"([^"]+)","label":"([^"]+)"/g)]
        .map(([, id, label]) => [id, ALIASES.find(([re]) => re.test(label))?.[1] ?? null]));
    res.end(JSON.stringify({ choices: [{ message: { content: JSON.stringify(reply) } }] }));
  });
}).listen(11555, "127.0.0.1");

const BASE = "http://localhost:3111";
const app = spawn("node_modules/.bin/next", ["start", "-p", "3111", "-H", "127.0.0.1"], {
  env: { ...process.env, LLM_BASE_URL: "http://127.0.0.1:11555/v1", LLM_MODEL: "", SUPABASE_URL: "", SUPABASE_SECRET_KEY: "", DATA_DIR: ".data/e2e" },
  stdio: "ignore",
});

let browser;
try {
  await rm(".data/e2e", { recursive: true, force: true });
  for (let i = 0; i < 60 && !(await fetch(BASE).catch(() => null)); i++) await new Promise((r) => setTimeout(r, 500));

  let launch = {};
  if (process.env.USE_SPARTICUZ) {
    const { default: packed } = await import("@sparticuz/chromium");
    launch = { executablePath: await packed.executablePath(), args: packed.args };
  }
  browser = await chromium.launch(launch);
  const page = await browser.newPage({ viewport: { width: 1280, height: 860 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));

  // 1. documents -> profile
  await page.goto(BASE);
  await page.setInputFiles('input[type=file]', ["aadhaar", "income_certificate", "caste_certificate", "domicile_certificate", "ssc_marksheet", "hsc_marksheet", "bonafide"].map((n) => `samples/${n}.png`));
  await page.getByRole("button", { name: "Read documents" }).click();
  await page.getByText("Please review them").waitFor({ timeout: 120000 });
  await page.getByRole("button", { name: "Save profile" }).click();
  await page.getByText("Saved.").waitFor({ timeout: 10000 });
  const profile = JSON.parse(await readFile(".data/e2e/profile.json", "utf8"));
  console.log("profile fields:", Object.keys(profile).length);
  assert.equal(profile.fullName, "Asha Ramesh Patil");
  assert.equal(profile.aadhaar, "999999990019");
  assert.equal(profile.annualIncome, "180000");

  // 2. agent fills all pages
  await page.goto(`${BASE}/demo`);
  const panel = page.frameLocator("#panel");
  const portal = page.frameLocator("#portal");
  await panel.getByText("Model: qwen-stand-in").waitFor();
  await panel.getByRole("button", { name: "Fill all pages" }).click();
  await panel.getByText("Reached the final page").waitFor({ timeout: 60000 });
  const value = (sel) => portal.locator(sel).evaluate((el) => (el.tagName === "SELECT" ? el.selectedOptions[0].text : el.value));
  assert.equal(await value("#talukaSel"), "Haveli");
  assert.equal(await value("#yearSel"), "3rd Year");
  assert.equal(await value("#hscPct"), "81.67");
  assert.equal(await value("#sscPct"), "88.40");
  assert.equal(await portal.locator("[name=declaration]").isChecked(), false, "agent must not accept declarations");
  assert.equal(await portal.locator("#done").isVisible(), false);

  // 3. approval gates
  await panel.getByRole("button", { name: "Review & submit…" }).click();
  await panel.getByText("Read and tick this yourself").waitFor();
  await portal.locator("[name=declaration]").check();
  await panel.getByRole("button", { name: "Review & submit…" }).click();
  const approve = panel.getByRole("button", { name: "Approve and submit" });
  assert.equal(await approve.isDisabled(), true);
  await page.screenshot({ path: ".data/approval.png" });
  await portal.locator("[name=declaration]").uncheck(); // tamper after review
  await panel.locator("#word").fill("SUBMIT");
  await approve.click();
  await panel.getByText("changed after your review").waitFor();
  assert.equal(await portal.locator("#done").isVisible(), false);
  await portal.locator("[name=declaration]").check();
  await panel.getByRole("button", { name: "Review & submit…" }).click();
  await panel.locator("#word").fill("SUBMIT");
  await approve.click();
  await panel.getByText("Submitted with your approval").waitFor();
  assert.equal(await portal.locator("#done").isVisible(), true);

  // 4. differently worded form uses the model
  await page.getByRole("link", { name: "Differently worded form" }).click();
  await portal.locator("#q1").waitFor();
  await panel.getByRole("button", { name: "Fill this page" }).click();
  await panel.getByText("field(s) need you").or(panel.getByText("Page filled")).waitFor({ timeout: 30000 });
  assert.equal(await portal.locator("#q1").inputValue(), "Asha Ramesh Patil");
  assert.equal(await portal.locator("#q2").inputValue(), "14/08/2005");
  assert.equal(await portal.locator("#q3").inputValue(), "180000");
  assert.equal(await portal.locator("#q4").inputValue(), "9000000001");
  assert.equal(await portal.locator("#q5").inputValue(), "Demo College of Engineering, Pune");
  assert.equal(await portal.locator("#q6").inputValue(), "411001");
  assert.equal(await portal.locator("#q7").inputValue(), "", "OTP stays empty");
  assert.equal(await portal.locator("[name=agree]").isChecked(), false);
  await page.screenshot({ path: ".data/alt.png" });

  // 5. the API refuses government pages and foreign origins
  const post = (pageUrl, headers = {}) => fetch(`${BASE}/api/plan`, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify({ pageUrl, fields: [] }) });
  assert.equal((await post("https://mahadbt2.maharashtra.gov.in/")).status, 403); // string check only, no request is made to it
  assert.equal((await fetch(`${BASE}/api/profile`, { headers: { Origin: "https://evil.example" } })).status, 403);
  // 6. extension code path (panel.js -> content.js -> engine.js), with a stand-in for Chrome's messaging.
  // This checks our code, not Chrome itself: load the unpacked extension by hand to check the manifest.
  const tab = await browser.newPage();
  await tab.addInitScript(() => { window.chrome = { runtime: { id: "x", onMessage: { addListener: (fn) => (window.listener = fn) } } }; });
  await tab.goto(`${BASE}/mock-portal/index.html`);
  await tab.addScriptTag({ path: "extension/engine.js" });
  await tab.addScriptTag({ path: "extension/content.js" });
  const side = await browser.newPage();
  side.on("pageerror", (e) => errors.push(e.message));
  await side.exposeFunction("toTab", (msg) => tab.evaluate((m) => new Promise((reply) => window.listener(m, { id: "x" }, reply)), msg));
  await side.addInitScript(() => { window.chrome = { runtime: { id: "x" }, tabs: { query: async () => [{ id: 1 }], sendMessage: (_, msg) => window.toTab(msg) } }; });
  await side.route("http://localhost:3000/**", async (route) => route.fulfill({ response: await route.fetch({ url: route.request().url().replace(":3000", ":3111") }) }));
  await side.goto(`${BASE}/agent/panel.html`);
  await side.getByRole("button", { name: "Fill all pages" }).click();
  await side.getByText("Reached the final page").waitFor({ timeout: 60000 });
  assert.equal(await tab.locator("#talukaSel").evaluate((el) => el.selectedOptions[0].text), "Haveli");

  assert.deepEqual(errors, []);
  console.log("E2E PASSED");
} finally {
  await browser?.close();
  app.kill();
  model.close();
}

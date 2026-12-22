/* Panel UI. Runs as the extension side panel, or inside the web app's /demo page. */
const inExtension = !!globalThis.chrome?.runtime?.id;
const API = inExtension ? "http://localhost:3000" : "";
const $ = (id) => document.getElementById(id);

/** Call a FormAgent command in the page being filled. */
async function page(cmd, ...args) {
  if (inExtension) {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const reply = await chrome.tabs.sendMessage(tab.id, { cmd, args }).catch(() => {
      throw new Error("Open a local practice form in this tab (and reload it once).");
    });
    if (reply.error) throw new Error(reply.error);
    return reply.result;
  }
  const win = window.parent.document.getElementById("portal").contentWindow;
  if (!win.FormAgent) {
    win.FORM_AGENT_SELF = location.host;
    await new Promise((resolve, reject) => {
      const script = win.document.createElement("script");
      script.src = "/agent/engine.js";
      script.onload = resolve;
      script.onerror = reject;
      win.document.head.append(script);
    });
  }
  return win.FormAgent[cmd](...args);
}

async function api(path, body) {
  const res = await fetch(API + path, body && { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .catch(() => { throw new Error("The web app is not running (npm run dev)."); });
  const json = await res.json();
  if (!res.ok) throw new Error(json.error || res.statusText);
  return json;
}

function item(textContent, className) {
  const li = document.createElement("li");
  li.textContent = textContent;
  li.className = className;
  $("results").append(li);
}
const say = (message) => { $("message").textContent = message; };

async function fillPage() {
  const scan = await page("scan");
  const { plan } = await api("/api/plan", { pageUrl: scan.url, fields: scan.fields, useAi: $("useAi").checked });
  const results = await page("fill", plan);
  let gaps = 0;
  for (const p of plan) {
    const r = results.find((x) => x.id === p.id);
    const filled = scan.fields.find((f) => f.id === p.id).value;
    if (r?.ok) item(`${p.label}: ${r.note || p.value}${p.status === "ai" ? " (AI match — please verify)" : ""}`, p.status === "ai" ? "ai" : "ok");
    else if (r) { item(`${p.label}: ${r.note}`, "warn"); gaps++; }
    else if (p.status === "manual") item(`${p.label}: left for you`, "");
    else if (!filled) { item(`${p.label}: ${p.status === "missing" ? "not in your profile" : "not recognised"} — fill it yourself`, "warn"); gaps++; }
  }
  return gaps;
}

async function fillAll() {
  for (let step = 0; step < 15; step++) {
    const gaps = await fillPage();
    const moved = await page("next");
    if (moved.blocked) return say(`Stopped: please complete ${moved.blocked.map((b) => b.label).join(", ")}, then press Fill all pages again.`);
    if (!moved.moved) return say(moved.final ? `Reached the final page${gaps ? " (some fields need you)" : ""}. Read the declaration, then Review & submit.` : "No Next button found. Check the page.");
    await new Promise((r) => setTimeout(r, 300));
  }
}

async function review() {
  const prep = await page("prepareSubmit");
  if (!prep.ready) {
    prep.reasons.forEach((r) => item(r, "warn"));
    return say("Not ready to submit yet.");
  }
  $("summary").replaceChildren(...prep.summary.flatMap((row) => {
    const dt = document.createElement("dt"), dd = document.createElement("dd");
    dt.textContent = row.label;
    dd.textContent = row.value;
    return [dt, dd];
  }));
  $("approval").hidden = false;
  $("approval").dataset.token = prep.token;
  $("word").value = "";
  $("approve").disabled = true;
}

function run(action) {
  return async () => {
    const buttons = document.querySelectorAll("button");
    buttons.forEach((b) => (b.disabled = true));
    $("results").replaceChildren();
    $("approval").hidden = true;
    say("Working…");
    try {
      say("");
      await action();
    } catch (error) {
      say(error.message);
    } finally {
      buttons.forEach((b) => (b.disabled = b.id === "approve"));
    }
  };
}

$("auto").onclick = run(fillAll);
$("fill").onclick = run(async () => { const gaps = await fillPage(); say(gaps ? `${gaps} field(s) need you.` : "Page filled. Check it, then continue."); });
$("next").onclick = run(async () => {
  const moved = await page("next");
  say(moved.moved ? "Moved to the next page." : moved.blocked ? `Complete first: ${moved.blocked.map((b) => b.label).join(", ")}` : "No Next button here.");
});
$("review").onclick = run(review);
$("word").oninput = () => { $("approve").disabled = $("word").value !== "SUBMIT"; };
$("cancel").onclick = () => { $("approval").hidden = true; say("Cancelled. Nothing was submitted."); };
$("approve").onclick = async () => {
  if ($("word").value !== "SUBMIT") return;
  const token = $("approval").dataset.token;
  $("approval").hidden = true;
  try {
    await page("submit", token);
    say("Submitted with your approval.");
  } catch (error) {
    say(error.message);
  }
};

api("/api/health").then(
  (h) => { $("status").textContent = `Model: ${h.model ?? "not running (rules only)"} · Storage: ${h.storage}`; },
  (e) => { $("status").textContent = e.message; },
);

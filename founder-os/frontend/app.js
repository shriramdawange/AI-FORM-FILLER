"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let S = null;
let chatStarted = false;
const apiKey = () => localStorage.getItem("fos_api_key") || "";

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  const key = apiKey();
  if (key) headers["X-API-Key"] = key;
  const r = await fetch(path, { ...opts, headers });
  if (!r.ok) throw new Error((await r.text().catch(() => "")) || r.status);
  return r.json();
}
async function apiBlob(path) {
  const headers = {};
  const key = apiKey();
  if (key) headers["X-API-Key"] = key;
  const r = await fetch(path, { headers });
  if (!r.ok) throw new Error((await r.text().catch(() => "")) || r.status);
  return r.blob();
}
function download(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), 3600);
}

/* ---------- navigation ---------- */
function show(view) {
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
  document.querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  if (view === "assistant" && !chatStarted) {
    chatStarted = true;
    addMsg("assistant", "Hey. I'm your Chief of Staff — I know your tasks, goals, projects and memory, and I can act on them.\nTell me what to plan, add, remember, or complete. Or tap a suggestion above.");
  }
  if (view === "settings") loadSettings();
  if (view === "automations") loadAutomations();
}
document.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));

/* ---------- dashboard render ---------- */
function pill(task) {
  const today = new Date().toISOString().slice(0, 10);
  const overdue = task.status !== "done" && task.due_at && String(task.due_at).slice(0, 10) < today;
  return `<span class="pill ${esc(task.priority)}">${esc(task.priority)}</span>` +
    (overdue ? `<span class="pill overdue">overdue</span>` : "") +
    (task.due_at ? `<span class="pill">${esc(String(task.due_at).slice(0, 10))}</span>` : "") +
    `<span class="pill">~${esc(task.estimate_minutes || 45)}m</span>`;
}
function taskRow(t) {
  const done = t.status === "done";
  return `<div class="row ${done ? "done" : ""}">
    <input type="checkbox" data-complete="${esc(t.id)}" ${done ? "checked" : ""} aria-label="complete">
    <div class="grow"><div class="title">${esc(t.title)}</div></div>${pill(t)}
    <button class="btn small" data-del-task="${esc(t.id)}" type="button">✕</button></div>`;
}
function blocksOf(plan) {
  if (!plan) return [];
  return plan.blocks || plan.data?.blocks || [];
}
function render() {
  if (!S) return;
  const m = S.model || {};
  $("#modelLine").textContent = m.local_available
    ? `${m.local_model} · local` : m.cloud_configured ? "cloud model" : "offline mode (rules)";
  const h = new Date().getHours();
  const name = S.profile?.display_name || "Founder";
  $("#greeting").textContent = `${h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"}, ${name}.`;
  $("#dateLine").textContent = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }) +
    ` · ${S.store === "supabase" ? "Supabase cloud" : "local store"}` + (S.auth_required ? " · key protected" : "");
  $("#focusScore").textContent = S.focus_score + "%";
  $("#taskBadge").textContent = S.pending_count || "";

  const stats = [
    [S.pending_count, "pending tasks"],
    [S.overdue.length, "overdue"],
    [(S.calendar_events || []).length, "events · 7 days"],
    [S.done_today, "done today"],
    [S.learning_minutes_week + "m", "learning this week"],
    [S.learning_streak_days + "d", "learning streak"],
  ];
  $("#statsRow").innerHTML = stats.map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${l}</span></div>`).join("");

  const blocks = blocksOf(S.today_plan);
  const overflow = S.today_plan?.overflow || S.today_plan?.data?.overflow || [];
  $("#todayPlan").innerHTML = blocks.length
    ? blocks.map((b) => `<div class="block ${esc(b.kind)}"><time>${esc(b.start)}–${esc(b.end)}</time><span>${esc(b.title)}</span></div>`).join("") +
      (overflow.length ? `<div class="overflow">Doesn't fit: ${esc(overflow.join("; "))}</div>` : "")
    : `<p class="muted">No plan yet. Tap “Plan my day” and I’ll build a realistic schedule from your deadlines.</p>`;

  const att = [];
  S.overdue.forEach((t) => att.push(`<div class="row"><div class="grow"><div class="title">${esc(t.title)}</div><small class="muted">was due ${esc(String(t.due_at).slice(0, 10))}</small></div><span class="pill overdue">overdue</span></div>`));
  (S.weekly_insights || []).forEach((i) => att.push(`<div class="row"><div class="grow">${esc(i)}</div></div>`));
  $("#attention").innerHTML = att.length ? att.join("") : `<p class="muted">Nothing overdue. Clean.</p>`;

  const pending = S.tasks.filter((t) => t.status !== "done");
  const pri = { urgent: 0, high: 1, medium: 2, low: 3 };
  pending.sort((a, b) => (pri[a.priority] ?? 2) - (pri[b.priority] ?? 2) || String(a.due_at || "9999").localeCompare(String(b.due_at || "9999")));
  $("#topTasks").innerHTML = pending.length ? pending.slice(0, 5).map(taskRow).join("") : `<p class="muted">No pending tasks.</p>`;

  const open = S.tasks.filter((t) => t.status !== "done");
  const done = S.tasks.filter((t) => t.status === "done");
  $("#taskList").innerHTML =
    (open.length ? open.map(taskRow).join("") : `<p class="muted">No open tasks.</p>`) +
    (done.length ? `<h2 style="margin-top:14px">Completed</h2>` + done.map(taskRow).join("") : "");

  $("#goalList").innerHTML = S.goals.length ? S.goals.map((g) => `
    <div class="row"><div class="grow">
      <div class="title">${esc(g.title)}</div>
      ${g.why ? `<small class="muted">${esc(g.why)}</small>` : ""}
      <div class="bar"><i style="width:${esc(g.progress || 0)}%"></i></div>
    </div><span class="pill">${esc(g.progress || 0)}%</span>
    <input type="number" min="0" max="100" value="${esc(g.progress || 0)}" data-goal-progress="${esc(g.id)}" style="width:64px" title="Set progress %">
    </div>`).join("") : `<p class="muted">No goals yet. Add your first big one.</p>`;
  $("#projectList").innerHTML = S.projects.length ? S.projects.map((p) => `
    <div class="row"><div class="grow"><div class="title">${esc(p.name)}</div></div><span class="pill">${esc(p.status || "")}</span></div>`).join("")
    : `<p class="muted">No projects yet.</p>`;

  $("#memoryList").innerHTML = S.memories.length ? [...S.memories].reverse().map((mm) => `
    <div class="mem"><span class="cat">${esc(mm.category)}</span>
      <div>${esc(mm.content)}</div>
      <button class="btn small" data-del-mem="${esc(mm.id)}" type="button">Forget this</button></div>`).join("")
    : `<p class="muted">Memory is empty. Tell me something worth remembering.</p>`;

  $("#learningStats").innerHTML = [
    [S.learning_minutes_week + "m", "this week"],
    [S.learning_streak_days + "d", "streak"],
    [S.learning.length, "sessions logged"],
  ].map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${l}</span></div>`).join("");
  $("#learningList").innerHTML = S.learning.length ? [...S.learning].reverse().map((l) => `
    <div class="row"><div class="grow"><div class="title">${esc(l.topic)}</div>
    <small class="muted">${esc(String(l.created_at || "").slice(0, 10))}</small></div>
    <span class="pill">${esc(l.minutes)} min</span></div>`).join("")
    : `<p class="muted">No sessions yet. Log your first one — streaks start today.</p>`;

  // calendar (next 7 days, grouped by date)
  const evs = S.calendar_events || [];
  if (!evs.length) {
    $("#calendarList").innerHTML = `<p class="muted">No events in the next 7 days. Import an .ics below and your planner will protect that time.</p>`;
  } else {
    const byDay = {};
    evs.forEach((e) => { const d = String(e.starts_at).slice(0, 10); (byDay[d] = byDay[d] || []).push(e); });
    $("#calendarList").innerHTML = Object.keys(byDay).sort().map((d) => `
      <div class="cal-day"><h3>${esc(new Date(d + "T00:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }))}</h3>
      ${byDay[d].map((e) => `<div class="row"><time class="cal-time">${esc(String(e.starts_at).slice(11, 16))}–${esc(String(e.ends_at).slice(11, 16))}</time>
        <div class="grow"><div class="title">${esc(e.title)}</div>${e.location ? `<small class="muted">${esc(e.location)}</small>` : ""}</div>
        <button class="btn small" data-del-ev="${esc(e.id)}" type="button">✕</button></div>`).join("")}</div>`).join("");
  }

  bindRows();
}
function bindRows() {
  document.querySelectorAll("[data-complete]").forEach((c) => c.addEventListener("change", async () => {
    await api(`/api/tasks/${c.dataset.complete}`, { method: "PATCH", body: JSON.stringify({ status: c.checked ? "done" : "todo" }) });
    await refresh();
  }));
  document.querySelectorAll("[data-del-task]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/tasks/${b.dataset.delTask}`, { method: "DELETE" }); await refresh();
  }));
  document.querySelectorAll("[data-del-mem]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/memory/${b.dataset.delMem}`, { method: "DELETE" }); await refresh(); toast("Forgotten.");
  }));
  document.querySelectorAll("[data-del-ev]").forEach((b) => b.addEventListener("click", async () => {
    await api(`/api/calendar/${b.dataset.delEv}`, { method: "DELETE" }); await refresh(); toast("Event removed.");
  }));
  document.querySelectorAll("[data-goal-progress]").forEach((inp) => inp.addEventListener("change", async () => {
    const g = S.goals.find((x) => x.id === inp.dataset.goalProgress);
    await api(`/api/goals/${inp.dataset.goalProgress}`, { method: "PATCH", body: JSON.stringify({ title: g.title, progress: Number(inp.value) }) });
    await refresh(); toast("Goal progress updated.");
  }));
}
async function refresh() {
  try { S = await api("/api/state"); render(); }
  catch (e) { toast("Backend not reachable: " + e.message); }
}

/* ---------- chat ---------- */
function addMsg(role, text, actions) {
  const box = $("#chatBox");
  const d = document.createElement("div");
  d.className = "msg " + role;
  const tools = (actions || []).filter((a) => a.tool).map((a) => a.tool).join(", ");
  d.innerHTML = esc(text) + (tools ? `<span class="tools">ran: ${esc(tools)}</span>` : "");
  box.appendChild(d);
  box.scrollTop = box.scrollHeight;
  return d;
}
async function sendChat(text) {
  if (!text.trim()) return;
  addMsg("user", text);
  const thinking = addMsg("assistant", "Working on it…");
  try {
    const r = await api("/api/chat", { method: "POST", body: JSON.stringify({ message: text }) });
    thinking.innerHTML = esc(r.reply) + (r.actions?.length ? `<span class="tools">ran: ${esc(r.actions.map((a) => a.tool).join(", "))}</span>` : "");
    $("#chatBox").scrollTop = $("#chatBox").scrollHeight;
  } catch (e) {
    thinking.textContent = "Couldn't reach the backend: " + e.message;
  }
  await refresh();
}
$("#chatForm").addEventListener("submit", (e) => {
  e.preventDefault();
  const v = $("#chatInput").value; $("#chatInput").value = "";
  sendChat(v);
});
$("#chipRow").addEventListener("click", (e) => { if (e.target.tagName === "BUTTON") sendChat(e.target.textContent); });

/* ---------- forms & actions ---------- */
$("#taskForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/api/tasks", { method: "POST", body: JSON.stringify({
    title: $("#taskTitle").value, priority: $("#taskPriority").value,
    due_at: $("#taskDue").value || null, estimate_minutes: Number($("#taskMins").value || 45) }) });
  e.target.reset(); $("#taskMins").value = 45;
  await refresh(); toast("Task added.");
});
$("#goalForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/api/goals", { method: "POST", body: JSON.stringify({ title: $("#goalTitle").value, why: $("#goalWhy").value }) });
  e.target.reset(); await refresh(); toast("Goal added.");
});
$("#projectForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/api/projects", { method: "POST", body: JSON.stringify({ name: $("#projectName").value }) });
  e.target.reset(); await refresh(); toast("Project added.");
});
$("#memoryForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/api/memory", { method: "POST", body: JSON.stringify({ content: $("#memoryText").value, category: $("#memoryCat").value }) });
  e.target.reset(); await refresh(); toast("Remembered.");
});
$("#memorySearchBtn").addEventListener("click", async () => {
  const q = $("#memorySearch").value.trim(); if (!q) return;
  const r = await api(`/api/memory/search?q=${encodeURIComponent(q)}`);
  $("#memoryResults").innerHTML = r.hits.length
    ? `<div class="card"><h2>Matches for “${esc(q)}”</h2>` + r.hits.map((h) =>
        `<div class="mem"><span class="cat">${esc(h.category)} · score ${esc(h.score)}</span><div>${esc(h.chunk_text)}</div></div>`).join("") + `</div>`
    : `<p class="muted">Nothing in memory matches that yet.</p>`;
});
$("#learningForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/api/learning", { method: "POST", body: JSON.stringify({ topic: $("#learnTopic").value, minutes: Number($("#learnMins").value || 45) }) });
  e.target.reset(); $("#learnMins").value = 45;
  await refresh(); toast("Session logged. Streak updated.");
});
$("#planBtn").addEventListener("click", async () => {
  show("assistant");
  await sendChat("Plan my day");
});
$("#seedBtn").addEventListener("click", async () => {
  const r = await api("/api/seed", { method: "POST" });
  toast(r.seeded ? "Demo data loaded — look around." : "Demo data already present.");
  await refresh();
});
$("#reportBtn").addEventListener("click", async () => {
  const r = await api("/api/report/weekly");
  const lines = [
    `Tasks completed this week: ${r.tasks_done_week}`,
    `Learning minutes this week: ${r.learning_minutes_week}`,
    r.overdue.length ? `Overdue: ${r.overdue.join("; ")}` : "Overdue: none",
    "", "Insights:",
    ...r.insights.map((i) => "• " + i),
  ];
  $("#reportOut").innerHTML = `<pre style="white-space:pre-wrap;margin:0;font:inherit">${esc(lines.join("\n"))}</pre>`;
});

/* ---------- calendar ---------- */
$("#icsFile").addEventListener("change", async (e) => {
  const f = e.target.files[0];
  if (f) $("#icsText").value = await f.text();
});
$("#icsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const text = $("#icsText").value.trim();
  if (!text) { toast("Paste .ics contents or pick a file first."); return; }
  try {
    const r = await api("/api/calendar/import-ics", { method: "POST", body: JSON.stringify({ ics_text: text }) });
    toast(`Calendar: ${r.added} imported, ${r.skipped} duplicates skipped.`);
    $("#icsText").value = "";
    await refresh();
  } catch (err) { toast("Import failed: " + err.message); }
});
$("#icsSyncBtn").addEventListener("click", async () => {
  try {
    const r = await api("/api/calendar/sync", { method: "POST" });
    toast(`Feed synced: ${r.added} new events.`);
    await refresh();
  } catch (err) { toast("Sync failed: " + err.message); }
});

/* ---------- automations ---------- */
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
async function loadAutomations() {
  try {
    const { automations } = await api("/api/automations");
    $("#automationList").innerHTML = automations.length ? automations.map((a) => `
      <div class="row"><div class="grow">
        <div class="title">${esc(a.name)}</div>
        <small class="muted">${esc(a.kind)} · at ${esc(a.schedule)} · ${(a.days || [0,1,2,3,4,5,6]).map((d) => DAYS[d]).join(" ")}
        ${a.last_run_at ? "· last ran " + esc(String(a.last_run_at).slice(0, 16).replace("T", " ")) : "· not run yet"}</small>
      </div>
      <label class="switch"><input type="checkbox" data-auto-enabled="${esc(a.id)}" ${a.enabled ? "checked" : ""}> on</label>
      <button class="btn small" data-auto-run="${esc(a.id)}" type="button">Run now</button></div>`).join("")
      : `<p class="muted">No automations. Defaults are created on first run.</p>`;
    document.querySelectorAll("[data-auto-enabled]").forEach((c) => c.addEventListener("change", async () => {
      const a = automations.find((x) => x.id === c.dataset.autoEnabled);
      await api(`/api/automations/${a.id}`, { method: "PATCH", body: JSON.stringify({
        name: a.name, kind: a.kind, schedule: a.schedule, days: a.days, enabled: c.checked }) });
      toast(c.checked ? "Automation on." : "Automation paused.");
    }));
    document.querySelectorAll("[data-auto-run]").forEach((b) => b.addEventListener("click", async () => {
      const r = await api(`/api/automations/${b.dataset.autoRun}/run`, { method: "POST" });
      toast(r.summary.split("\n")[0]);
      await loadAutomations(); await refresh();
    }));
  } catch (e) { $("#automationList").innerHTML = `<p class="muted">Couldn't load: ${esc(e.message)}</p>`; }
}

/* ---------- settings ---------- */
async function loadSettings() {
  $("#apiKeyInput").value = apiKey();
  try {
    const s = await api("/api/settings");
    const m = s.model || {};
    const row = (k, v) => `<div class="row"><span class="muted" style="width:170px">${k}</span><div class="grow">${v}</div></div>`;
    $("#settingsStatus").innerHTML =
      row("Store", esc(s.store)) +
      row("Model", m.local_available ? `${esc(m.local_model)} (local)` : m.cloud_configured ? "cloud model" : "offline rules") +
      row("Embeddings", esc(m.embed_model)) +
      row("Telegram", s.notifications.telegram ? "configured" : "not configured") +
      row("Webhook", s.notifications.webhook ? "configured" : "not configured") +
      row("Calendar feed", s.calendar_feed_configured ? "configured" : "not configured") +
      row("API-key auth", s.auth_required ? "required" : "off (trusted network)") +
      row("Timezone", esc(s.timezone));
    const p = s.profile || {}, prefs = p.preferences || {};
    $("#prefName").value = p.display_name || "";
    $("#prefStart").value = prefs.work_start || "09:00";
    $("#prefEnd").value = prefs.work_end || "21:00";
    $("#prefLunch").value = prefs.lunch_minutes ?? 45;
  } catch (e) {
    $("#settingsStatus").innerHTML = `<p class="muted">Couldn't load settings: ${esc(e.message)} — if you set a server API key, paste it below first.</p>`;
  }
}
$("#keyForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const v = $("#apiKeyInput").value.trim();
  if (v) localStorage.setItem("fos_api_key", v); else localStorage.removeItem("fos_api_key");
  toast(v ? "Key saved in this browser." : "Key cleared.");
  await loadSettings(); await refresh();
});
$("#prefsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  await api("/api/settings", { method: "PATCH", body: JSON.stringify({
    display_name: $("#prefName").value.trim() || null,
    work_start: $("#prefStart").value, work_end: $("#prefEnd").value,
    lunch_minutes: Number($("#prefLunch").value || 45) }) });
  await refresh(); toast("Routine saved — future plans will use it.");
});
$("#notifyTestBtn").addEventListener("click", async () => {
  try {
    const r = await api("/api/notify/test", { method: "POST" });
    toast(r.sent?.length ? `Sent via ${r.sent.join(", ")}.` : "No channel configured (set TELEGRAM_* or NOTIFY_WEBHOOK_URL in .env).");
  } catch (e) { toast("Test failed: " + e.message); }
});
$("#exportBtn").addEventListener("click", async () => {
  try { download(await apiBlob("/api/export"), `founder-os-export-${new Date().toISOString().slice(0, 10)}.json`); toast("Export downloaded."); }
  catch (e) { toast("Export failed: " + e.message); }
});
$("#backupBtn").addEventListener("click", async () => {
  try { download(await apiBlob("/api/backup"), "founder-os-backup.db"); toast("Backup downloaded."); }
  catch (e) { toast("Backup: " + e.message + " (Supabase store — use Export instead)"); }
});
$("#importFile").addEventListener("change", async (e) => {
  const f = e.target.files[0]; if (!f) return;
  try {
    const data = JSON.parse(await f.text());
    const r = await api("/api/import", { method: "POST", body: JSON.stringify({ data, confirm: true }) });
    toast("Import complete: " + Object.entries(r.imported).map(([k, v]) => `${k}:${v}`).join(", "));
    await refresh();
  } catch (err) { toast("Import failed: " + err.message); }
  e.target.value = "";
});

/* ---------- worker polling (safety net if server worker is off) ---------- */
setInterval(async () => {
  try {
    const r = await api("/api/worker/tick", { method: "POST" });
    if (r.notifications?.length) toast(r.notifications[0].slice(0, 140));
  } catch { /* offline or locked behind a key — ignore */ }
}, 120000);

/* ---------- PWA ---------- */
if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "localhost" || location.hostname === "127.0.0.1")) {
  navigator.serviceWorker.register("/static/sw.js").catch(() => {});
}

refresh();

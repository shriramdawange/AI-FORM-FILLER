"use strict";
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let S = null; // last /api/state
let chatStarted = false;

async function api(path, opts) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  if (!r.ok) throw new Error((await r.text().catch(() => "")) || r.status);
  return r.json();
}
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => (t.hidden = true), 3200);
}

/* ---------- navigation ---------- */
function show(view) {
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
  document.querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  if (view === "assistant" && !chatStarted) {
    chatStarted = true;
    addMsg("assistant", "Hey. I'm your Chief of Staff — I know your tasks, goals, projects and memory, and I can act on them.\nTell me what to plan, add, remember, or complete. Or tap a suggestion above.");
  }
}
document.querySelectorAll("[data-view]").forEach((b) => b.addEventListener("click", () => show(b.dataset.view)));

/* ---------- dashboard ---------- */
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
function render() {
  if (!S) return;
  const m = S.model || {};
  $("#modelLine").textContent = m.local_available
    ? `${m.local_model} · local` : m.cloud_configured ? "cloud model" : "offline mode (rules)";
  const h = new Date().getHours();
  $("#greeting").textContent = `${h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"}, Founder.`;
  $("#dateLine").textContent = new Date().toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" }) +
    ` · ${S.store === "supabase" ? "Supabase cloud" : "local store"}`;
  $("#focusScore").textContent = S.focus_score + "%";
  $("#taskBadge").textContent = S.pending_count || "";

  const stats = [
    [S.pending_count, "pending tasks"],
    [S.overdue.length, "overdue"],
    [S.done_today, "done today"],
    [S.learning_minutes_week + "m", "learning this week"],
    [S.learning_streak_days + "d", "learning streak"],
    [S.goals.length, "active goals"],
  ];
  $("#statsRow").innerHTML = stats.map(([v, l]) => `<div class="stat"><b>${esc(v)}</b><span>${l}</span></div>`).join("");

  // today plan
  const plan = S.today_plan;
  $("#todayPlan").innerHTML = plan && plan.data?.blocks?.length || plan?.blocks?.length
    ? (plan.blocks || plan.data.blocks).map((b) =>
        `<div class="block ${esc(b.kind)}"><time>${esc(b.start)}–${esc(b.end)}</time><span>${esc(b.title)}</span></div>`).join("") +
      ((plan.overflow || plan.data?.overflow) ? `<div class="overflow">Doesn't fit: ${esc(((plan.overflow || plan.data.overflow) || []).join("; "))}</div>` : "")
    : `<p class="muted">No plan yet. Tap “Plan my day” and I’ll build a realistic schedule from your deadlines.</p>`;

  // attention
  const att = [];
  S.overdue.forEach((t) => att.push(`<div class="row"><div class="grow"><div class="title">${esc(t.title)}</div><small class="muted">was due ${esc(String(t.due_at).slice(0, 10))}</small></div><span class="pill overdue">overdue</span></div>`));
  (S.weekly_insights || []).forEach((i) => att.push(`<div class="row"><div class="grow">${esc(i)}</div></div>`));
  $("#attention").innerHTML = att.length ? att.join("") : `<p class="muted">Nothing overdue. Clean.</p>`;

  // top tasks
  const pending = S.tasks.filter((t) => t.status !== "done");
  const pri = { urgent: 0, high: 1, medium: 2, low: 3 };
  pending.sort((a, b) => (pri[a.priority] ?? 2) - (pri[b.priority] ?? 2) || String(a.due_at || "9999").localeCompare(String(b.due_at || "9999")));
  $("#topTasks").innerHTML = pending.length ? pending.slice(0, 5).map(taskRow).join("") : `<p class="muted">No pending tasks.</p>`;

  // tasks view
  const open = S.tasks.filter((t) => t.status !== "done");
  const done = S.tasks.filter((t) => t.status === "done");
  $("#taskList").innerHTML =
    (open.length ? open.map(taskRow).join("") : `<p class="muted">No open tasks.</p>`) +
    (done.length ? `<h2 style="margin-top:14px">Completed</h2>` + done.map(taskRow).join("") : "");

  // goals & projects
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

  // memory
  $("#memoryList").innerHTML = S.memories.length ? [...S.memories].reverse().map((mm) => `
    <div class="mem"><span class="cat">${esc(mm.category)}</span>
      <div>${esc(mm.content)}</div>
      <button class="btn small" data-del-mem="${esc(mm.id)}" type="button">Forget this</button></div>`).join("")
    : `<p class="muted">Memory is empty. Tell me something worth remembering.</p>`;

  // learning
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
    r.overdue.length ? `Overdue: ${r.overdue.join("; ")}` : "Overdue: none 🎉".replace(" 🎉", ""),
    "", "Insights:",
    ...r.insights.map((i) => "• " + i),
  ];
  $("#reportOut").innerHTML = `<pre style="white-space:pre-wrap;margin:0;font:inherit">${esc(lines.join("\n"))}</pre>`;
});

refresh();

/* DOM engine: reads a form, fills it, moves between pages, and submits only with a fresh approval. */
(() => {
  const BLOCKED = /mahadbt|(^|\.)gov(\.[a-z]{2})?$|(^|\.)nic\.in$/i;
  const PROTECTED = /otp|captcha|password|declar|agree|consent|certify|undertak|terms|i hereby/i;
  const NEXT = /^\s*(save\s*(&|and)\s*)?(next|continue)\b/i;
  const RISKY = /submit|final|pay|confirm|declar|delete|withdraw/i;
  const APPROVAL_MS = 120000;
  let pending = null; // one-time approval created by prepareSubmit()

  function guard() {
    const host = location.hostname.replace(/\.$/, "");
    const local = ["localhost", "127.0.0.1", "[::1]"].includes(host);
    if (BLOCKED.test(host) || !(local || window.FORM_AGENT_SELF === location.host))
      throw new Error("Refused: this agent only works on local practice forms.");
  }

  const text = (node) => (node?.textContent || "").replace(/\s+/g, " ").trim();
  const norm = (s) => String(s).toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
  const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";
  const controls = (root = document) =>
    [...root.querySelectorAll("input, select, textarea")].filter((el) => !["hidden", "submit", "button", "reset", "image"].includes(el.type));

  function labelFor(el) {
    const own = el.labels?.[0];
    if (own) {
      const copy = own.cloneNode(true);
      copy.querySelectorAll("input, select, textarea, small").forEach((n) => n.remove());
      if (text(copy)) return text(copy);
    }
    const by = el.getAttribute("aria-labelledby");
    return (by && text(document.getElementById(by))) || el.getAttribute("aria-label") || text(el.closest("tr")?.querySelector("td, th")) || el.placeholder || el.name || el.id;
  }

  const radios = (el) => controls(el.form || document).filter((r) => r.type === "radio" && r.name === el.name);
  const isProtected = (el, label) => ["checkbox", "password", "file"].includes(el.type) || PROTECTED.test(`${label} ${el.name} ${el.id}`);

  function describe() {
    const seen = new Set();
    let n = 0;
    return controls().filter(visible).flatMap((el) => {
      if (el.type === "radio") {
        if (seen.has(el.name)) return [];
        seen.add(el.name);
      }
      el.dataset.faId ||= `fa-${Date.now().toString(36)}-${n++}`;
      const group = el.type === "radio" && el.closest('[role="radiogroup"], fieldset');
      const label = group ? group.getAttribute("aria-label") || text(group.querySelector("legend")) || el.name : labelFor(el);
      const options = el.tagName === "SELECT" ? [...el.options].filter((o) => o.value).map((o) => text(o))
        : el.type === "radio" ? radios(el).map(labelFor) : [];
      const value = el.type === "radio" ? radios(el).find((r) => r.checked)?.value || ""
        : el.type === "checkbox" ? (el.checked ? "checked" : "") : el.type === "password" || el.type === "file" ? "" : el.value;
      return [{
        id: el.dataset.faId, name: el.name || el.id, label, type: el.tagName === "SELECT" ? "select" : el.type,
        section: text(el.closest("fieldset")?.querySelector("legend")), options, value,
        required: el.required, protected: isProtected(el, label),
      }];
    });
  }

  const ALIASES = [
    ["open", "general"], ["firstyear", "1styear", "fy", "1"], ["secondyear", "2ndyear", "sy", "2"],
    ["thirdyear", "3rdyear", "ty", "3"], ["fourthyear", "4thyear", "final year", "4"],
    ["male", "m"], ["female", "f"], ["maharashtrastateboard", "maharashtraboard", "msbshse"],
  ].map((g) => g.map(norm));

  function matches(optionTexts, wanted) {
    const w = norm(wanted);
    const same = [w, ...(ALIASES.find((g) => g.includes(w)) || [])];
    return optionTexts.some((t) => same.includes(norm(t)));
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  function emit(el) {
    for (const type of ["input", "change", "blur"]) el.dispatchEvent(new Event(type, { bubbles: true }));
  }

  async function setValue(el, value) {
    if (el.tagName === "SELECT") {
      // Dependent dropdowns (district -> taluka) load late: wait briefly for the option.
      for (let i = 0; i < 25; i++) {
        const option = !el.disabled && [...el.options].find((o) => o.value && matches([o.value, o.text], value));
        if (option) { el.value = option.value; emit(el); return null; }
        await sleep(100);
      }
      return `"${value}" is not in the list`;
    }
    if (el.disabled || el.readOnly) return "Field is locked";
    if (el.type === "radio") {
      const radio = radios(el).find((r) => matches([r.value, labelFor(r)], value));
      if (!radio) return `No "${value}" choice`;
      radio.click();
      return null;
    }
    let v = value;
    if (el.type !== "date" && /^\d{4}-\d{2}-\d{2}$/.test(v) && /dd\s*[/-]\s*mm/i.test(el.placeholder || ""))
      v = v.split("-").reverse().join(el.placeholder.includes("-") ? "-" : "/");
    if (el.maxLength > 0 && v.length > el.maxLength) return "Value is longer than the field allows";
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);
    emit(el);
    return el.value === v ? null : "The form did not accept the value";
  }

  async function fill(items) {
    guard();
    pending = null;
    const results = [];
    for (const item of items) {
      if (!item.value || !["ready", "ai"].includes(item.status)) continue;
      const el = document.querySelector(`[data-fa-id="${CSS.escape(item.id)}"]`);
      if (!el || !visible(el)) { results.push({ id: item.id, ok: false, note: "Field disappeared" }); continue; }
      if (isProtected(el, labelFor(el))) continue; // second line of defence
      const current = el.type === "radio" ? radios(el).find((r) => r.checked)?.value : el.value;
      if (current) { results.push({ id: item.id, ok: true, note: "Kept what was already there" }); continue; }
      const note = await setValue(el, item.value);
      if (!note) el.style.outline = item.status === "ai" ? "3px solid #f59e0b" : "3px solid #16a34a";
      results.push({ id: item.id, ok: !note, note: note || "" });
    }
    return results;
  }

  function problems(list) {
    const out = [];
    const seen = new Set();
    for (const el of list) {
      if (el.type === "radio" && seen.has(el.name)) continue;
      seen.add(el.name);
      if (!el.willValidate || el.checkValidity()) continue;
      out.push({ label: labelFor(el), problem: el.validationMessage });
    }
    return out;
  }

  function check() {
    guard();
    return problems(controls().filter((el) => visible(el) && !isProtected(el, labelFor(el))));
  }

  const buttons = () => [...document.querySelectorAll("button, input[type=submit], input[type=button]")].filter((b) => visible(b) && !b.disabled);
  const caption = (b) => text(b) || b.value || "";
  const nextButton = () => buttons().find((b) => NEXT.test(caption(b)) && !RISKY.test(caption(b)));
  const submitButton = () => buttons().find((b) => /submit/i.test(caption(b)));

  function next() {
    guard();
    const button = nextButton();
    if (!button) return { moved: false, final: !!submitButton() };
    if (check().length) return { moved: false, blocked: check() };
    button.click();
    return { moved: true };
  }

  function snapshot(form) {
    return JSON.stringify(controls(form).map((el) => [el.name || el.id, ["checkbox", "radio"].includes(el.type) ? el.checked : el.value]));
  }

  function prepareSubmit() {
    guard();
    pending = null;
    const button = submitButton();
    if (!button) return { ready: false, reasons: ["No Submit button on this page yet."] };
    const form = button.form || document.body;
    const all = controls(form);
    const reasons = all.filter((el) => el.type === "checkbox" && PROTECTED.test(`${labelFor(el)} ${el.name}`) && !el.checked)
      .map((el) => `Read and tick this yourself: "${labelFor(el)}"`);
    reasons.push(...problems(all.filter((el) => el.type !== "checkbox")).map((p) => `${p.label}: ${p.problem}`));
    if (reasons.length) return { ready: false, reasons };
    const summary = all.filter((el) => !["password", "file"].includes(el.type) && (el.type === "radio" ? el.checked : el.value))
      .map((el) => ({
        label: el.type === "radio" ? el.closest('[role="radiogroup"]')?.getAttribute("aria-label") || el.name : labelFor(el),
        value: el.type === "checkbox" ? (el.checked ? "Ticked by you" : "Not ticked") : el.tagName === "SELECT" ? text(el.selectedOptions[0]) : el.type === "radio" ? labelFor(el) : el.value,
      }));
    pending = { token: crypto.randomUUID(), snap: snapshot(form), button, form, at: Date.now() };
    return { ready: true, token: pending.token, summary };
  }

  function submit(token) {
    guard();
    const approval = pending;
    pending = null; // single use
    if (!approval || approval.token !== token) throw new Error("No valid approval. Review the form again.");
    if (Date.now() - approval.at > APPROVAL_MS) throw new Error("Approval expired. Review the form again.");
    if (!approval.button.isConnected || snapshot(approval.form) !== approval.snap) throw new Error("The form changed after your review. Review it again.");
    approval.button.click();
    return { submitted: true };
  }

  globalThis.FormAgent = {
    scan: () => { guard(); pending = null; return { url: location.href, fields: describe() }; },
    fill, check, next, prepareSubmit, submit,
  };
})();

"use client";

import { useEffect, useState } from "react";
import type { Conflict, Found } from "@/lib/extract";
import { FIELDS, type Profile } from "@/lib/fields";

type Meta = Record<string, { source: string; warning?: string }>;

const button = "rounded-md px-4 py-2 text-sm font-medium disabled:opacity-40";

export default function Home() {
  const [health, setHealth] = useState<{ ocr: boolean; model: string | null; storage: string }>();
  const [profile, setProfile] = useState<Profile>({});
  const [meta, setMeta] = useState<Meta>({});
  const [conflicts, setConflicts] = useState<Conflict[]>([]);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [files, setFiles] = useState<File[]>([]);
  const [useAi, setUseAi] = useState(true);
  const [keep, setKeep] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notes, setNotes] = useState<string[]>([]);

  useEffect(() => {
    fetch("/api/health").then((r) => r.json()).then(setHealth).catch(() => {});
    fetch("/api/profile").then((r) => r.json()).then((j) => (j.profile ? setProfile(j.profile) : setNotes([j.error]))).catch(() => {});
  }, []);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setNotes([]);
    try {
      await task();
    } catch (e) {
      setNotes([(e as Error).message]);
    } finally {
      setBusy(false);
    }
  }

  const extract = () => run(async () => {
    const body = new FormData();
    files.forEach((f) => body.append("files", f));
    body.set("useAi", String(useAi));
    body.set("keep", String(keep));
    const res = await fetch("/api/extract", { method: "POST", body });
    const json = await res.json();
    if (!res.ok) throw new Error(json.error);
    const found: Found[] = [...json.fields, ...json.derived];
    // Anything the student already typed or saved is not overwritten.
    setProfile((old) => ({ ...Object.fromEntries(found.map((f) => [f.key, f.value])), ...old }));
    setMeta(Object.fromEntries(found.map((f) => [f.key, f])));
    setConflicts(json.conflicts);
    setNotes([`Found ${found.length} values. Please review them, then save.`, ...json.problems]);
  });

  const save = () => run(async () => {
    const res = await fetch("/api/profile", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(profile) });
    const json = await res.json();
    setErrors(json.errors ?? {});
    if (!res.ok) throw new Error(json.error);
    setProfile(json.profile);
    setNotes(["Saved. You can now open the agent demo or use the extension."]);
  });

  const erase = () => run(async () => {
    if (!confirm("Delete your saved profile and stored documents?")) return;
    const res = await fetch("/api/profile", { method: "DELETE" });
    if (!res.ok) throw new Error((await res.json()).error);
    setProfile({});
    setMeta({});
    setConflicts([]);
    setNotes(["Deleted."]);
  });

  return (
    <main className="mx-auto max-w-3xl space-y-5 p-5">
      <header>
        <h1 className="text-2xl font-bold">AI Form Filler</h1>
        <p className="text-sm text-slate-600">Practice forms only. Government websites are blocked. Nothing is submitted without your approval.</p>
        {health && (
          <p className="mt-1 text-xs text-slate-500">
            OCR: {health.ocr ? "running" : "not running"} · Local model: {health.model ?? "not running"} · Storage: {health.storage}
          </p>
        )}
      </header>

      <section className="space-y-3 rounded-lg border bg-white p-4">
        <h2 className="font-semibold">1. Upload documents</h2>
        <input type="file" multiple accept=".png,.jpg,.jpeg,.pdf,.txt" aria-label="Documents" className="block w-full text-sm"
          onChange={(e) => setFiles([...(e.target.files ?? [])])} />
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={useAi} onChange={(e) => setUseAi(e.target.checked)} /> Use my local model for values the rules miss</label>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={keep} onChange={(e) => setKeep(e.target.checked)} /> Keep copies in Supabase Storage (private bucket)</label>
        <button className={`${button} bg-blue-700 text-white`} disabled={busy || !files.length} onClick={extract}>{busy ? "Working…" : "Read documents"}</button>
      </section>

      {notes.length > 0 && <ul role="status" className="rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm">{notes.map((n) => <li key={n}>{n}</li>)}</ul>}

      {conflicts.map((c) => (
        <div key={c.key} className="rounded-lg border border-amber-400 bg-amber-50 p-3 text-sm">
          <b>Documents disagree about “{FIELDS.find((f) => f.key === c.key)?.label}”.</b> Pick the correct one:
          <div className="mt-2 flex flex-wrap gap-2">
            {c.values.map((v) => (
              <button key={v.value} className={`${button} border bg-white`} onClick={() => setProfile((p) => ({ ...p, [c.key]: v.value }))}>{v.value} <span className="text-slate-500">({v.source})</span></button>
            ))}
          </div>
        </div>
      ))}

      <section className="rounded-lg border bg-white p-4">
        <h2 className="font-semibold">2. Review your details</h2>
        {[...new Set(FIELDS.map((f) => f.group))].map((group) => (
          <fieldset key={group} className="mt-4">
            <legend className="mb-2 text-sm font-semibold text-slate-500">{group}</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              {FIELDS.filter((f) => f.group === group).map((f) => (
                <label key={f.key} className="text-sm">
                  {f.label}
                  <input className={`mt-1 w-full rounded border p-2 ${errors[f.key] ? "border-red-600" : meta[f.key]?.warning ? "border-amber-500" : "border-slate-300"}`}
                    value={profile[f.key] ?? ""} autoComplete="off"
                    placeholder={f.key === "dob" ? "YYYY-MM-DD" : ""}
                    onChange={(e) => setProfile((p) => ({ ...p, [f.key]: e.target.value }))} />
                  <span className={`block text-xs ${errors[f.key] ? "text-red-700" : "text-slate-500"}`}>
                    {errors[f.key] ?? (meta[f.key] ? `${meta[f.key].source}${meta[f.key].warning ? ` · ${meta[f.key].warning}` : ""}` : "")}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
        ))}
        <div className="mt-5 flex flex-wrap gap-3">
          <button className={`${button} bg-blue-700 text-white`} disabled={busy} onClick={save}>Save profile</button>
          <a className={`${button} bg-slate-900 text-white`} href="/demo">Open agent demo →</a>
          <button className={`${button} text-red-700`} disabled={busy} onClick={erase}>Delete my data</button>
        </div>
      </section>
    </main>
  );
}

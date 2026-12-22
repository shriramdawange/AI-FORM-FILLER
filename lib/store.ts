import { createClient } from "@supabase/supabase-js";
import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import type { Profile } from "./fields";

const ID = "default"; // single-student local app
const LOCAL = () => path.join(process.env.DATA_DIR || path.join(process.cwd(), ".data"), "profile.json");
const SENSITIVE = ["aadhaar"];

export const usingSupabase = () => !!(process.env.SUPABASE_URL && process.env.SUPABASE_SECRET_KEY);

function supabase() {
  return createClient(process.env.SUPABASE_URL!, process.env.SUPABASE_SECRET_KEY!, { auth: { persistSession: false } });
}

function key() {
  const k = Buffer.from(process.env.DATA_ENCRYPTION_KEY || "", "hex");
  if (k.length !== 32) throw new Error("Set DATA_ENCRYPTION_KEY (64 hex characters) before using Supabase");
  return k;
}

export function encrypt(text: string) {
  const iv = randomBytes(12);
  const c = createCipheriv("aes-256-gcm", key(), iv);
  const body = Buffer.concat([c.update(text, "utf8"), c.final()]);
  return `enc:${Buffer.concat([iv, c.getAuthTag(), body]).toString("base64")}`;
}

export function decrypt(value: string) {
  if (!value.startsWith("enc:")) return value;
  const raw = Buffer.from(value.slice(4), "base64");
  const d = createDecipheriv("aes-256-gcm", key(), raw.subarray(0, 12));
  d.setAuthTag(raw.subarray(12, 28));
  return Buffer.concat([d.update(raw.subarray(28)), d.final()]).toString("utf8");
}

export async function loadProfile(): Promise<Profile> {
  if (usingSupabase()) {
    const { data, error } = await supabase().from("student_profiles").select("data").eq("id", ID).maybeSingle();
    if (error) throw new Error(`Supabase: ${error.message}`);
    const profile: Profile = data?.data ?? {};
    for (const k of SENSITIVE) if (profile[k]) profile[k] = decrypt(profile[k]);
    return profile;
  }
  try {
    return JSON.parse(await readFile(LOCAL(), "utf8"));
  } catch (e) {
    if ((e as NodeJS.ErrnoException).code === "ENOENT") return {};
    throw e;
  }
}

export async function saveProfile(profile: Profile) {
  if (usingSupabase()) {
    const data = { ...profile };
    for (const k of SENSITIVE) if (data[k]) data[k] = encrypt(data[k]);
    const { error } = await supabase().from("student_profiles").upsert({ id: ID, data, updated_at: new Date().toISOString() });
    if (error) throw new Error(`Supabase: ${error.message}`);
    return;
  }
  await mkdir(path.dirname(LOCAL()), { recursive: true });
  await writeFile(LOCAL(), JSON.stringify(profile, null, 2), { mode: 0o600 });
}

export async function deleteProfile() {
  if (usingSupabase()) {
    const bucket = supabase().storage.from("student-documents");
    const { data: files } = await bucket.list(ID);
    if (files?.length) await bucket.remove(files.map((f) => `${ID}/${f.name}`));
    const { error } = await supabase().from("student_profiles").delete().eq("id", ID);
    if (error) throw new Error(`Supabase: ${error.message}`);
    return;
  }
  await rm(LOCAL(), { force: true });
}

/** Optional copy of an uploaded document in the private Supabase bucket. */
export async function keepDocument(name: string, bytes: Uint8Array, type: string) {
  if (!usingSupabase()) return false;
  const safe = name.replace(/[^\w.-]/g, "_").slice(-80);
  const { error } = await supabase().storage.from("student-documents")
    .upload(`${ID}/${safe}`, bytes, { contentType: type || "application/octet-stream", upsert: true });
  if (error) throw new Error(`Supabase storage: ${error.message}`);
  return true;
}

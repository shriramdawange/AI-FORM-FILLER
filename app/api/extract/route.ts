import { aiExtract } from "@/lib/ai-extract";
import { extractFromText, merge, type DocumentText, type Found } from "@/lib/extract";
import { FIELD_KEYS } from "@/lib/fields";
import { keepDocument } from "@/lib/store";

const MAX = 10 * 1024 * 1024;

async function readDocument(file: File): Promise<string> {
  if (/\.txt$/i.test(file.name)) return file.text();
  const body = new FormData();
  body.set("file", file, file.name);
  const res = await fetch(`${process.env.OCR_URL || "http://127.0.0.1:8001"}/ocr`, { method: "POST", body, signal: AbortSignal.timeout(120_000) })
    .catch(() => { throw new Error("OCR service is not running (see README: ocr-service)"); });
  const json = await res.json();
  if (!res.ok) throw new Error(json.detail || "OCR failed");
  return json.text;
}

export async function POST(req: Request) {
  const form = await req.formData();
  const files = form.getAll("files").filter((f): f is File => f instanceof File);
  if (!files.length || files.length > 10) return Response.json({ error: "Upload 1–10 documents" }, { status: 400 });

  const docs: DocumentText[] = [];
  const problems: string[] = [];
  for (const file of files) {
    try {
      if (file.size > MAX) throw new Error("larger than 10 MB");
      docs.push({ name: file.name, text: await readDocument(file) });
      if (form.get("keep") === "true") await keepDocument(file.name, new Uint8Array(await file.arrayBuffer()), file.type);
    } catch (e) {
      problems.push(`${file.name}: ${(e as Error).message}`);
    }
  }

  const found: Found[] = docs.flatMap(extractFromText);
  if (form.get("useAi") === "true") {
    for (const doc of docs) {
      const missing = new Set(FIELD_KEYS.filter((k) => !found.some((f) => f.key === k)));
      found.push(...(await aiExtract(doc, missing)));
    }
  }
  return Response.json({ ...merge(found), problems });
}

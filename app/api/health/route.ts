import { pickModel } from "@/lib/llm";
import { usingSupabase } from "@/lib/store";

export const dynamic = "force-dynamic";

export async function GET() {
  const ocr = await fetch(`${process.env.OCR_URL || "http://127.0.0.1:8001"}/health`, { signal: AbortSignal.timeout(2000) })
    .then((r) => r.ok).catch(() => false);
  return Response.json({ ocr, model: await pickModel(), storage: usingSupabase() ? "supabase" : "local file" });
}

/** Talks to a locally running model through an OpenAI-compatible API (Ollama, LM Studio, llama.cpp). */
const base = () => (process.env.LLM_BASE_URL || "http://127.0.0.1:11434/v1").replace(/\/$/, "");

export async function pickModel(): Promise<string | null> {
  try {
    const res = await fetch(`${base()}/models`, { signal: AbortSignal.timeout(2000) });
    const ids: string[] = ((await res.json()).data ?? []).map((m: { id: string }) => m.id);
    const wanted = process.env.LLM_MODEL;
    if (wanted) return ids.includes(wanted) ? wanted : null;
    return ids.find((id) => /qwen.*coder/i.test(id)) ?? ids.find((id) => /qwen/i.test(id)) ?? null;
  } catch {
    return null;
  }
}

/** Ask for a JSON object. Returns null on any failure so callers fall back to rule-only behaviour. */
export async function askJson(system: string, user: string): Promise<unknown | null> {
  const model = await pickModel();
  if (!model) return null;
  try {
    const res = await fetch(`${base()}/chat/completions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: AbortSignal.timeout(120_000),
      body: JSON.stringify({
        model, temperature: 0, response_format: { type: "json_object" },
        messages: [{ role: "system", content: system }, { role: "user", content: user }],
      }),
    });
    const text: string = (await res.json()).choices?.[0]?.message?.content ?? "";
    const json = text.slice(text.indexOf("{"), text.lastIndexOf("}") + 1);
    return json ? JSON.parse(json) : null;
  } catch {
    return null;
  }
}

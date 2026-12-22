import { z } from "zod";
import { buildPlan, FormFieldSchema } from "@/lib/map";
import { loadProfile } from "@/lib/store";
import { targetAllowed } from "@/lib/target";

const Body = z.object({ pageUrl: z.string(), useAi: z.boolean().default(false), fields: z.array(FormFieldSchema).max(150) });

export async function POST(req: Request) {
  const body = Body.safeParse(await req.json().catch(() => null));
  if (!body.success) return Response.json({ error: "Invalid request" }, { status: 400 });
  const self = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? undefined;
  if (!targetAllowed(body.data.pageUrl, self))
    return Response.json({ error: "This agent only works on local practice forms. Government sites are blocked." }, { status: 403 });
  try {
    const profile = await loadProfile();
    if (!Object.keys(profile).length) return Response.json({ error: "No saved profile yet. Upload documents and save first." }, { status: 409 });
    return Response.json({ plan: await buildPlan(body.data.fields, profile, body.data.useAi) });
  } catch (e) {
    return Response.json({ error: (e as Error).message }, { status: 500 });
  }
}

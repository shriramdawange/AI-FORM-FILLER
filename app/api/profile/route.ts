import { deleteProfile, loadProfile, saveProfile } from "@/lib/store";
import { ProfileSchema, validateProfile } from "@/lib/validate";

export const dynamic = "force-dynamic";

const fail = (e: unknown, status = 500) => Response.json({ error: (e as Error).message }, { status });

export async function GET() {
  try {
    return Response.json({ profile: await loadProfile() });
  } catch (e) {
    return fail(e);
  }
}

export async function PUT(req: Request) {
  const parsed = ProfileSchema.safeParse(await req.json().catch(() => null));
  if (!parsed.success) return fail(new Error("Invalid profile"), 400);
  const errors = validateProfile(parsed.data);
  if (Object.keys(errors).length) return Response.json({ error: "Please fix the highlighted fields", errors }, { status: 422 });
  try {
    await saveProfile(parsed.data);
    return Response.json({ profile: parsed.data });
  } catch (e) {
    return fail(e);
  }
}

export async function DELETE() {
  try {
    await deleteProfile();
    return Response.json({ ok: true });
  } catch (e) {
    return fail(e);
  }
}

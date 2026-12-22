import { NextResponse, type NextRequest } from "next/server";
import { requestAllowed } from "./lib/request-guard";

export function proxy(req: NextRequest) {
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host");
  if (!requestAllowed(host, req.headers.get("origin"), process.env.PREVIEW_HOST_SUFFIX))
    return NextResponse.json({ error: "Request blocked: not from this app or its extension" }, { status: 403 });
  return NextResponse.next();
}

export const config = { matcher: "/api/:path*" };

/** Reject cross-site writes to the LLM routes: a no-cors POST would still spend LLM budget. */

import { NextResponse, type NextRequest } from "next/server";

function isCrossSite(origin: string, host: string | null): boolean {
  try {
    return new URL(origin).host !== host;
  } catch {
    return true; // e.g. the opaque origin "null" of a sandboxed frame
  }
}

export function proxy(request: NextRequest) {
  const origin = request.headers.get("origin");
  const isWrite = request.method !== "GET" && request.method !== "HEAD";
  if (isWrite && origin !== null && isCrossSite(origin, request.headers.get("host"))) {
    return NextResponse.json({ error: "Cross-site requests are not allowed" }, { status: 403 });
  }
  return NextResponse.next();
}

export const config = {
  matcher: "/api/:path*",
};

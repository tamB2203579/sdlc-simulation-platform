/**
 * Refuse cross-site writes to the LLM routes under `/api`.
 *
 * A page on another site can send a "simple" no-cors POST (text/plain body) without a preflight; it
 * cannot read the answer but would still spend LLM budget. Browsers always send `Origin` on such a
 * request, so a write whose Origin is not this app's own host is rejected. Requests without `Origin`
 * (same-origin GET, curl) pass.
 */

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

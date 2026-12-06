/** Reject cross-site writes to the Next.js and Flask APIs. */

import { localizedErrorResponse } from "@/lib/api-error";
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
    return localizedErrorResponse(request, "serverMessages.crossSite", 403);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/api/:path*", "/flask/api/:path*"],
};

import { NextRequest, NextResponse } from "next/server";

export function proxy(request: NextRequest) {
  const tenant = process.env.TENANT_ID;
  if (!tenant) return NextResponse.next();
  const host = request.headers.get("host")?.toLowerCase();
  const origin = process.env.WEB_ORIGIN;
  const health =
    host === "127.0.0.1:3001" && request.nextUrl.pathname === "/health/live";
  if (
    !health &&
    (!origin ||
      !host ||
      (origin !== "https://" + host && origin + ":443" !== "https://" + host) ||
      ["x-tenant-id", "x-tenant", "x-tenant-slug", "x-folio-tenant"].some((k) =>
        request.headers.has(k),
      ))
  ) {
    return new NextResponse(null, {
      status: 421,
      headers: { "Cache-Control": "no-store" },
    });
  }
  const response = NextResponse.next();
  response.headers.set("X-Folio-Tenant", tenant);
  return response;
}

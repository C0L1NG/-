import { proxyAdminGet } from "@/lib/proxy";
import type { NextRequest } from "next/server";

export function GET(request: NextRequest) {
  return proxyAdminGet("payout-accounts/decisions", request);
}

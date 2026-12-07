import { proxyAgentGet } from "@/lib/proxy";
import type { NextRequest } from "next/server";

export function GET(request: NextRequest) {
  return proxyAgentGet("payout-accounts/decisions", request);
}

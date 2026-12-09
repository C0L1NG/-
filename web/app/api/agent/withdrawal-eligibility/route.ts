import type { NextRequest } from "next/server";
import { proxyAgentGet } from "@/lib/proxy";

export const GET = (request: NextRequest) =>
  proxyAgentGet("withdrawal-eligibility", request);

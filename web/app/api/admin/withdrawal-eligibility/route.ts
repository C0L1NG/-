import type { NextRequest } from "next/server";
import { proxyAdminGet } from "@/lib/proxy";

export const GET = (request: NextRequest) =>
  proxyAdminGet("withdrawal-eligibility", request);

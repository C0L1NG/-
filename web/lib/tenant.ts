// Only server configuration selects the upstream. Never copy a browser tenant header.
export function tenantHeaders(): Record<string, string> {
  const id = process.env.TENANT_ID;
  return id ? { "X-Folio-Tenant": id } : {};
}

export function checkTenant(response: Response) {
  const id = process.env.TENANT_ID;
  if (id && response.headers.get("x-folio-tenant") !== id)
    throw new Error("Unexpected upstream tenant");
}

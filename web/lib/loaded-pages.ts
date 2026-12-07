/** Refresh the entire visible window so inserts/refunds on earlier pages replace stale data.
 * Pages are fetched sequentially to bound server load; abort is delegated to the caller.
 * Offset pagination is not a cross-request database snapshot. Deduplicate concurrent inserts.
 */
export async function loadVisiblePages<
  T extends { id: string },
  P extends { items: T[]; totalPages: number },
>(lastPage: number, fetchPage: (page: number) => Promise<P>): Promise<P> {
  const first = await fetchPage(1);
  const items = new Map(first.items.map((item) => [item.id, item]));
  for (let page = 2; page <= Math.min(lastPage, first.totalPages); page++) {
    const next = await fetchPage(page);
    for (const item of next.items) items.set(item.id, item);
  }
  return { ...first, items: Array.from(items.values()) };
}

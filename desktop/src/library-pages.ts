export type LibraryPage<T> = { items: T[]; total: number; next_offset: number | null }

// Read every persisted page before applying local filters or building a fixed dataset.
export async function readLibraryPages<T>(method: string, params: Record<string, unknown> = {}) {
  const items: T[] = []
  let offset = 0
  while (true) {
    const page = await window.myocontrol.request<LibraryPage<T>>(method, {
      ...params,
      offset,
      limit: 200,
    })
    items.push(...page.items)
    if (page.next_offset == null) return items
    if (page.next_offset <= offset) throw new Error('The library returned an invalid next page')
    offset = page.next_offset
  }
}

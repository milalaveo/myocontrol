import type { Collection, RegistryDetail, RegistryFilterValues, RegistryPage } from '../types/cloud'
import { requestJson } from './http'

export const PAGE_SIZE = 25

export function listRegistry(
  collection: Collection,
  offset: number,
  signal: AbortSignal,
  filters: RegistryFilterValues = {},
) {
  const query = new URLSearchParams(filters)
  query.set('limit', String(PAGE_SIZE))
  query.set('offset', String(offset))
  return requestJson<RegistryPage>(`cloud/v1/${collection}?${query}`, {
    signal,
  })
}

export function getRegistryDetail(collection: Collection, id: string, signal: AbortSignal) {
  return requestJson<RegistryDetail>(`cloud/v1/${collection}/${encodeURIComponent(id)}`, {
    signal,
  })
}

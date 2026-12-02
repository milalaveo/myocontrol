import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import {
  Breadcrumb,
  BreadcrumbItem,
  Button,
  DataTableSkeleton,
  InlineLoading,
  IconButton,
  Pagination,
  TableContainer,
  Tile,
} from '@carbon/react'
import { ArrowLeft, ChartEvaluation, Renew, Reset } from '@carbon/icons-react'
import { collections } from '../config/collections'
import { useRegistry } from '../hooks/useRegistry'
import { PAGE_SIZE } from '../services/registry'
import type { Collection } from '../types/cloud'
import ErrorNotice from '../components/ErrorNotice'
import RegistryDetails from '../components/RegistryDetails'
import RegistryTable from '../components/RegistryTable'
import RegistryFilters from '../components/RegistryFilters'

export default function RegistryPage({ collection }: { collection: Collection }) {
  const config = collections[collection]
  const { id } = useParams()
  const [search, setSearch] = useSearchParams()
  const requestedPage = Number(search.get('page') ?? '1')
  const pageNumber =
    Number.isSafeInteger(requestedPage) && requestedPage > 0 && requestedPage <= 1_000_000
      ? requestedPage
      : 1
  const offset = (pageNumber - 1) * PAGE_SIZE
  const filters = useMemo(
    () =>
      Object.fromEntries(
        config.filters.flatMap((filter) => {
          const value = search.get(filter.key)
          return filter.options.some((option) => option.value === value)
            ? [[filter.key, value!]]
            : []
        }),
      ),
    [config, search],
  )
  const query = (search.get('q') ?? '').slice(0, 200)
  const [queryInput, setQueryInput] = useState(query)
  const sortBy = search.get('sort_by') ?? ''
  const sortKey = config.sortFields.includes(sortBy) ? sortBy : ''
  const sortDirection = search.get('sort_dir') === 'desc' ? 'desc' : 'asc'
  const options = useMemo(
    () => ({
      ...filters,
      ...(query.trim() ? { q: query.trim() } : {}),
      ...(sortKey ? { sort_by: sortKey, sort_dir: sortDirection } : {}),
    }),
    [filters, query, sortKey, sortDirection],
  )

  useEffect(() => setQueryInput(query), [query, collection])
  useEffect(() => {
    if (queryInput.trim() === query.trim()) return
    const timer = window.setTimeout(() => {
      const next = new URLSearchParams(search)
      if (queryInput.trim()) next.set('q', queryInput.trim())
      else next.delete('q')
      next.delete('page')
      setSearch(next, { replace: true })
    }, 300)
    return () => window.clearTimeout(timer)
  }, [queryInput, query, search, setSearch])

  const [refresh, setRefresh] = useState(0)
  const [selectedIds, setSelectedIds] = useState<string[]>([])
  const state = useRegistry(collection, offset, id, refresh, options)
  const navigate = useNavigate()
  const heading = useRef<HTMLHeadingElement>(null)

  useEffect(() => {
    document.title = `${id ? 'Registry details' : config.name} · MyoControl`
    heading.current?.focus()
  }, [collection, id, config.name])

  return (
    <>
      <Breadcrumb noTrailingSlash>
        <BreadcrumbItem>
          <Link to="/experiments">Cloud</Link>
        </BreadcrumbItem>
        <BreadcrumbItem isCurrentPage>{config.name}</BreadcrumbItem>
      </Breadcrumb>
      <div className="page-heading">
        <div>
          <span className="eyebrow">RESEARCH WORKSPACE</span>
          <h1 ref={heading} tabIndex={-1}>
            {config.name}
          </h1>
          <p className="supporting-text">{config.description}</p>
        </div>
        {id && (
          <Button
            kind="tertiary"
            renderIcon={Renew}
            disabled={state.status === 'loading'}
            onClick={() => setRefresh((value) => value + 1)}
          >
            Refresh
          </Button>
        )}
      </div>
      {state.status === 'error' && <ErrorNotice message={state.message} />}
      {collection === 'runs' && !id && (
        <p className="registry-workstation-link">
          <Link className="text-link" to="/experiments/jobs">
            Train source models on a workstation
          </Link>
        </p>
      )}
      {id ? (
        <section aria-busy={state.status === 'loading'} className="details-section">
          <Button
            kind="ghost"
            renderIcon={ArrowLeft}
            onClick={() => navigate(config.path + locationSearch(search))}
          >
            Back to {config.name.toLowerCase()}
          </Button>
          <Tile className="details-panel">
            <h2>Registry details</h2>
            {state.status === 'loading' ? (
              <InlineLoading description="Loading details…" />
            ) : (
              state.status === 'success' &&
              state.detail && <RegistryDetails detail={state.detail} />
            )}
          </Tile>
        </section>
      ) : (
        <section aria-label={config.name} aria-busy={state.status === 'loading'}>
          <TableContainer
            className="registry-table"
            title={config.title}
            description={config.tableDescription}
          >
            <RegistryFilters
              query={queryInput}
              onSearch={setQueryInput}
              searchLabel={`Search ${config.name.toLowerCase()}`}
              filters={config.filters}
              values={filters}
              label={`Filter ${config.name.toLowerCase()}`}
              onApply={(values) => {
                const next = new URLSearchParams(search)
                config.filters.forEach(({ key }) => {
                  if (values[key]) next.set(key, values[key])
                  else next.delete(key)
                })
                next.delete('page')
                setSearch(next)
              }}
              onClear={() => {
                const next = new URLSearchParams(search)
                config.filters.forEach((filter) => next.delete(filter.key))
                next.delete('page')
                setSearch(next)
              }}
              actions={
                <>
                  {collection === 'results' && (
                    <>
                      <Button
                        className="registry-compare-text"
                        size="lg"
                        disabled={selectedIds.length < 2}
                        onClick={() => navigate(`/results/compare?ids=${selectedIds.join(',')}`)}
                      >
                        Compare selected ({selectedIds.length})
                      </Button>
                      <IconButton
                        className="registry-compare-icon"
                        kind="primary"
                        size="lg"
                        label={`Compare selected (${selectedIds.length})`}
                        align="bottom-end"
                        disabled={selectedIds.length < 2}
                        onClick={() => navigate(`/results/compare?ids=${selectedIds.join(',')}`)}
                      >
                        <ChartEvaluation size={16} />
                      </IconButton>
                      {selectedIds.length > 0 && (
                        <IconButton
                          kind="ghost"
                          size="lg"
                          label="Clear selection"
                          align="bottom-end"
                          onClick={() => setSelectedIds([])}
                        >
                          <Reset size={16} />
                        </IconButton>
                      )}
                    </>
                  )}
                  <IconButton
                    kind="ghost"
                    size="lg"
                    label="Refresh"
                    align="bottom-end"
                    disabled={state.status === 'loading'}
                    onClick={() => setRefresh((value) => value + 1)}
                  >
                    <Renew size={16} />
                  </IconButton>
                </>
              }
            />
            {state.status === 'loading' ? (
              <div role="status" aria-label="Loading registry">
                <DataTableSkeleton
                  size="xl"
                  columnCount={collection === 'results' ? 7 : 6}
                  rowCount={5}
                  showHeader={false}
                  showToolbar={false}
                />
              </div>
            ) : state.status === 'error' ? (
              <Tile className="empty-state">
                <h2>Unable to load {config.name.toLowerCase()}</h2>
                <p>Refresh the workspace to try again.</p>
              </Tile>
            ) : state.page.items.length === 0 ? (
              <Tile className="empty-state">
                <config.icon size={48} />
                <h2>
                  {Object.keys(filters).length || query.trim()
                    ? `No ${config.name.toLowerCase()} match these filters`
                    : `No ${config.name.toLowerCase()} yet`}
                </h2>
                <p>
                  {Object.keys(filters).length || query.trim()
                    ? 'Change the search or filters to see matching records.'
                    : config.empty}
                </p>
              </Tile>
            ) : (
              <RegistryTable
                collection={collection}
                rows={state.page.items}
                sortKey={sortKey}
                sortDirection={sortDirection}
                onSort={(key) => {
                  const next = new URLSearchParams(search)
                  if (key === sortKey && sortDirection === 'desc') {
                    next.delete('sort_by')
                    next.delete('sort_dir')
                  } else {
                    next.set('sort_by', key)
                    next.set('sort_dir', key === sortKey ? 'desc' : 'asc')
                  }
                  next.delete('page')
                  setSearch(next)
                }}
                selectedIds={selectedIds}
                onToggle={
                  collection === 'results'
                    ? (itemId) =>
                        setSelectedIds((items) =>
                          items.includes(itemId)
                            ? items.filter((item) => item !== itemId)
                            : [...items, itemId],
                        )
                    : undefined
                }
                onSelect={(itemId) => navigate(`${config.path}/${itemId}${locationSearch(search)}`)}
              />
            )}
            {state.status === 'success' && (state.page.items.length > 0 || offset > 0) && (
              <Pagination
                size="lg"
                page={pageNumber}
                pageSize={PAGE_SIZE}
                pageSizes={[PAGE_SIZE]}
                pagesUnknown
                itemText={() =>
                  state.page.items.length
                    ? `${offset + 1}–${offset + state.page.items.length} items`
                    : '0 items'
                }
                isLastPage={state.page.next_offset == null}
                totalItems={offset + state.page.items.length}
                pageSizeInputDisabled
                onChange={({ page }) => {
                  const next = new URLSearchParams(search)
                  if (page > 1) next.set('page', String(page))
                  else next.delete('page')
                  setSearch(next)
                }}
              />
            )}
          </TableContainer>
        </section>
      )}
    </>
  )
}

function locationSearch(search: URLSearchParams) {
  return search.size ? `?${search}` : ''
}

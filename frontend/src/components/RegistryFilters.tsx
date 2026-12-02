import { useId, useRef, useState, type ReactNode } from 'react'
import {
  Button,
  Layer,
  Popover,
  PopoverContent,
  Select,
  SelectItem,
  TableToolbar,
  TableToolbarContent,
  TableToolbarSearch,
} from '@carbon/react'
import { Filter } from '@carbon/icons-react'
import type { RegistryFilter, RegistryFilterValues } from '../types/cloud'

export default function RegistryFilters({
  filters,
  values,
  onApply,
  onClear,
  actions,
  label = 'Filter table',
  query = '',
  onSearch,
  searchLabel = 'Search records',
}: {
  filters: readonly RegistryFilter[]
  values: RegistryFilterValues
  onApply: (values: RegistryFilterValues) => void
  onClear: () => void
  actions?: ReactNode
  label?: string
  query?: string
  onSearch?: (value: string) => void
  searchLabel?: string
}) {
  const [open, setOpen] = useState(false)
  const [draft, setDraft] = useState(values)
  const panelId = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const close = () => {
    setOpen(false)
    trigger.current?.focus()
  }
  if (!filters.length && !actions && !onSearch) return null
  return (
    <TableToolbar size="lg" aria-label="Table controls">
      <TableToolbarContent>
        {onSearch && (
          <TableToolbarSearch
            defaultExpanded={Boolean(query)}
            defaultValue={query}
            value={query}
            labelText={searchLabel}
            placeholder={searchLabel}
            onChange={(event, value) =>
              onSearch((value ?? (event ? event.target.value : '')).slice(0, 200))
            }
            onClear={() => onSearch('')}
          />
        )}
        {filters.length > 0 && (
          <Layer>
            <Popover
              open={open}
              isTabTip
              autoAlign
              align="bottom-end"
              onRequestClose={() => setOpen(false)}
            >
              <button
                ref={trigger}
                className="cds--toolbar-action"
                type="button"
                aria-label={label}
                aria-haspopup="dialog"
                aria-expanded={open}
                aria-controls={panelId}
                onClick={() => {
                  if (!open) setDraft(values)
                  setOpen(!open)
                }}
              >
                <Filter size={16} />
              </button>
              <PopoverContent
                id={panelId}
                hidden={!open}
                role="dialog"
                aria-label={label}
                className="registry-filter-popover"
              >
                <div className="registry-filter-fields">
                  {filters.map((filter) => (
                    <Select
                      key={filter.key}
                      id={`${panelId}-${filter.key}`}
                      labelText={filter.label}
                      helperText={filter.description}
                      value={draft[filter.key] ?? ''}
                      onChange={(event) =>
                        setDraft((current) => ({ ...current, [filter.key]: event.target.value }))
                      }
                    >
                      <SelectItem value="" text={filter.allLabel} />
                      {filter.options.map((option) => (
                        <SelectItem key={option.value} value={option.value} text={option.label} />
                      ))}
                    </Select>
                  ))}
                </div>
                <div className="registry-filter-actions">
                  <Button
                    kind="secondary"
                    onClick={() => {
                      onClear()
                      close()
                    }}
                  >
                    Reset filters
                  </Button>
                  <Button
                    kind="primary"
                    onClick={() => {
                      onApply(draft)
                      close()
                    }}
                  >
                    Apply filter
                  </Button>
                </div>
              </PopoverContent>
            </Popover>
          </Layer>
        )}
        {actions}
      </TableToolbarContent>
    </TableToolbar>
  )
}

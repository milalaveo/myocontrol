import { useId, useState, type ReactNode } from 'react'
import {
  IconButton,
  Select,
  SelectItem,
  TableToolbar,
  TableToolbarContent,
  Tag,
} from '@carbon/react'
import { Filter, Reset } from '@carbon/icons-react'
import type { RegistryFilter, RegistryFilterValues } from '../types/cloud'

export default function RegistryFilters({
  filters,
  values,
  onChange,
  onClear,
  actions,
  label = 'Filter table',
}: {
  filters: readonly RegistryFilter[]
  values: RegistryFilterValues
  onChange: (key: string, value: string) => void
  onClear: () => void
  actions?: ReactNode
  label?: string
}) {
  const [expanded, setExpanded] = useState(Object.keys(values).length > 0)
  const panelId = useId()
  if (!filters.length && !actions) return null
  return (
    <>
      <TableToolbar size="lg" aria-label="Table controls">
        <TableToolbarContent>
          <div className="registry-active-filters" role="status" aria-label="Active filters">
            {filters
              .filter((filter) => values[filter.key])
              .map((filter) => (
                <Tag key={filter.key} type="blue" size="sm" title={filter.label}>
                  {filter.options.find((option) => option.value === values[filter.key])?.label}
                </Tag>
              ))}
          </div>
          {Object.keys(values).length > 0 && (
            <IconButton
              kind="ghost"
              size="lg"
              label="Clear filters"
              align="bottom-end"
              onClick={onClear}
            >
              <Reset size={16} />
            </IconButton>
          )}
          {filters.length > 0 && (
            <IconButton
              kind="ghost"
              size="lg"
              label={label}
              align="bottom-end"
              aria-expanded={expanded}
              aria-controls={panelId}
              onClick={() => setExpanded((value) => !value)}
            >
              <Filter size={16} />
            </IconButton>
          )}
          {actions}
        </TableToolbarContent>
      </TableToolbar>
      {filters.length > 0 && (
        <section
          id={panelId}
          className="registry-filters"
          aria-label="Registry filters"
          hidden={!expanded}
        >
          {filters.map((filter) => (
            <Select
              key={filter.key}
              id={`registry-filter-${filter.key}`}
              labelText={filter.label}
              helperText={filter.description}
              value={values[filter.key] ?? ''}
              onChange={(event) => onChange(filter.key, event.target.value)}
            >
              <SelectItem value="" text={filter.allLabel} />
              {filter.options.map((option) => (
                <SelectItem key={option.value} value={option.value} text={option.label} />
              ))}
            </Select>
          ))}
        </section>
      )}
    </>
  )
}

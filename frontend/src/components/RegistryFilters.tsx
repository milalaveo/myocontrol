import { Button, Select, SelectItem } from '@carbon/react'
import type { RegistryFilter, RegistryFilterValues } from '../types/cloud'

export default function RegistryFilters({
  filters,
  values,
  onChange,
  onClear,
}: {
  filters: readonly RegistryFilter[]
  values: RegistryFilterValues
  onChange: (key: string, value: string) => void
  onClear: () => void
}) {
  if (!filters.length) return null
  return (
    <section className="registry-filters" aria-label="Registry filters">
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
      {Object.keys(values).length > 0 && (
        <Button kind="ghost" size="sm" onClick={onClear}>
          Clear filters
        </Button>
      )}
    </section>
  )
}

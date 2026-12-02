import {
  Button,
  Checkbox,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
} from '@carbon/react'
import { ArrowRight } from '@carbon/icons-react'
import { collections } from '../config/collections'
import type { Collection, RegistryRow } from '../types/cloud'
import { percentage, readable, statusColor } from '../utils/format'

export default function RegistryTable({
  collection,
  rows,
  onSelect,
  selectedIds = [],
  onToggle,
  sortKey = '',
  sortDirection = 'asc',
  onSort,
}: {
  collection: Collection
  rows: RegistryRow[]
  onSelect: (id: string) => void
  selectedIds?: string[]
  onToggle?: (id: string) => void
  sortKey?: string
  sortDirection?: 'asc' | 'desc'
  onSort?: (key: string) => void
}) {
  const config = collections[collection]
  const header = (key: string, label: string) => (
    <TableHeader
      isSortable={Boolean(onSort)}
      isSortHeader={sortKey === key}
      sortDirection={sortKey === key ? (sortDirection === 'asc' ? 'ASC' : 'DESC') : 'NONE'}
      onClick={() => onSort?.(key)}
    >
      {label}
    </TableHeader>
  )
  return (
    <div className="table-scroll" role="region" aria-label={`${config.name} table`} tabIndex={0}>
      <Table isSortable={Boolean(onSort)} size="xl" aria-label={config.name}>
        <TableHead>
          <TableRow>
            {onToggle && <TableHeader>Compare</TableHeader>}
            {header(
              'name',
              collection === 'models'
                ? 'Model'
                : collection === 'runs'
                  ? 'Experiment'
                  : 'Evaluation',
            )}
            {header('family', 'Family')}
            {header('condition', 'Condition')}
            {collection === 'results' ? (
              <>
                {header('accuracy', 'Accuracy')}
                {header('macro_f1', 'Macro F1')}
                {header('rest_false_activation_rate', 'Rest false activation')}
              </>
            ) : (
              <>
                {header(
                  collection === 'runs' ? 'status' : 'published_at',
                  collection === 'runs' ? 'Status' : 'Published',
                )}
                {collection === 'runs' && header('execution_location', 'Execution')}
              </>
            )}
            <TableHeader>Details</TableHeader>
          </TableRow>
        </TableHead>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.id}>
              {onToggle && (
                <TableCell>
                  <Checkbox
                    id={`compare-${row.id}`}
                    labelText={`Compare evaluation ${row.id}`}
                    hideLabel
                    checked={selectedIds.includes(row.id)}
                    disabled={!selectedIds.includes(row.id) && selectedIds.length >= 6}
                    onChange={() => onToggle(row.id)}
                  />
                </TableCell>
              )}
              <TableCell title={row.id}>
                <div className="registry-summary">
                  <div className="registry-row-heading">
                    <span
                      className="registry-row-name"
                      title={row.name || `${row.family.toUpperCase()} · ${readable(row.condition)}`}
                    >
                      {row.name || `${row.family.toUpperCase()} · ${readable(row.condition)}`}
                    </span>
                    {row.source_kind === 'synthetic' && (
                      <Tag type="purple" size="sm">
                        Synthetic demo
                      </Tag>
                    )}
                  </div>
                  <small
                    className="recording-secondary registry-row-metadata"
                    title={[`ID: ${row.id}`, row.target_participant_key, row.dataset_name]
                      .filter(Boolean)
                      .join(' · ')}
                  >
                    {[
                      collection !== 'models' ? row.id.slice(0, 8) : null,
                      row.target_participant_key,
                      row.dataset_name,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </small>
                </div>
              </TableCell>
              <TableCell>{row.family.toUpperCase()}</TableCell>
              <TableCell>{readable(row.condition)}</TableCell>
              {collection === 'results' ? (
                <>
                  <TableCell>{percentage(row.accuracy)}</TableCell>
                  <TableCell>{percentage(row.macro_f1)}</TableCell>
                  <TableCell title={row.rest_missing_reason ?? undefined}>
                    {percentage(row.rest_false_activation_rate)}
                  </TableCell>
                </>
              ) : (
                <>
                  <TableCell>
                    {collection === 'runs' ? (
                      <Tag type={statusColor(row.status)} size="sm">
                        {readable(row.status ?? 'unknown')}
                      </Tag>
                    ) : row.published_at ? (
                      new Date(row.published_at).toLocaleString()
                    ) : (
                      '—'
                    )}
                  </TableCell>
                  {collection === 'runs' && (
                    <TableCell>{readable(row.execution_location ?? '')}</TableCell>
                  )}
                </>
              )}
              <TableCell>
                <Button
                  kind="ghost"
                  size="sm"
                  renderIcon={ArrowRight}
                  aria-label={`View ${collection === 'models' ? row.name : row.id}`}
                  onClick={() => onSelect(row.id)}
                >
                  View
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

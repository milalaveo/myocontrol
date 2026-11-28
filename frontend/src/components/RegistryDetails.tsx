import {
  Accordion,
  AccordionItem,
  CodeSnippet,
  StructuredListBody,
  StructuredListCell,
  StructuredListRow,
  StructuredListWrapper,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
} from '@carbon/react'
import type { RegistryDetail } from '../types/cloud'
import { percentage, readable } from '../utils/format'
import SourcePackageDownload from './SourcePackageDownload'

const referenceRoutes: Record<string, string> = {
  model_id: '/models/',
  parent_model_id: '/models/',
  evaluated_model_id: '/models/',
  run_id: '/experiments/',
  manifest_id: '/datasets/',
}

export default function RegistryDetails({ detail }: { detail: RegistryDetail }) {
  if (!detail || typeof detail !== 'object') return null
  const entries = Object.entries(detail)
  const fields = entries.filter(
    ([key, value]) => key !== 'confusion_counts' && (value === null || typeof value !== 'object'),
  )
  const objects = entries.filter(
    ([key, value]) => key !== 'confusion_counts' && value !== null && typeof value === 'object',
  )
  const counts = detail.confusion_counts
  const metrics =
    detail.metrics && typeof detail.metrics === 'object'
      ? (detail.metrics as Record<string, unknown>)
      : null
  const perClass = Array.isArray(metrics?.per_class)
    ? (metrics.per_class as {
        class_code: string
        precision: number
        recall: number
        f1: number
        support: number
      }[])
    : []
  return (
    <>
      <StructuredListWrapper aria-label="Registry metadata">
        <StructuredListBody>
          {fields.map(([key, value]) => (
            <StructuredListRow key={key}>
              <StructuredListCell className="detail-label">{readable(key)}</StructuredListCell>
              <StructuredListCell className="detail-value">
                {typeof value === 'string' && referenceRoutes[key] ? (
                  <a className="text-link" href={referenceRoutes[key] + encodeURIComponent(value)}>
                    {readable(key.replace(/_id$/, ''))} · {value.slice(0, 8)}
                  </a>
                ) : value == null ? (
                  'N/A'
                ) : ['accuracy', 'macro_f1', 'rest_false_activation_rate'].includes(key) &&
                  typeof value === 'number' ? (
                  percentage(value)
                ) : typeof value === 'boolean' ? (
                  value ? (
                    'Yes'
                  ) : (
                    'No'
                  )
                ) : (
                  String(value)
                )}
              </StructuredListCell>
            </StructuredListRow>
          ))}
        </StructuredListBody>
      </StructuredListWrapper>
      {typeof detail.model_id === 'string' && (
        <p className="supporting-text">
          <a
            className="text-link"
            href={`/api/cloud/v1/models/${encodeURIComponent(detail.model_id)}/report`}
            target="_blank"
            rel="noreferrer"
          >
            Open saved model report
          </a>
          {' · '}
          <a
            className="text-link"
            href={`/api/cloud/v1/results/${encodeURIComponent(String(detail.id))}`}
            download={`evaluation-${String(detail.id)}.json`}
          >
            Download evaluation JSON
          </a>
        </p>
      )}
      {typeof detail.adaptation_method === 'string' && typeof detail.id === 'string' && (
        <p className="supporting-text">
          <a
            className="text-link"
            href={`/api/cloud/v1/models/${encodeURIComponent(detail.id)}/artifact`}
            download={`model-${detail.id}.json`}
          >
            Download model JSON
          </a>
        </p>
      )}
      {detail.condition === 'source_only' &&
        typeof detail.adaptation_method === 'string' &&
        typeof detail.id === 'string' && <SourcePackageDownload modelId={detail.id} />}
      {metrics && (
        <section className="result-metrics" aria-label="Saved evaluation metrics">
          <h3>Evaluation summary</h3>
          <p className="supporting-text">
            Computed by the local executor on the frozen test. These values are displayed from the
            saved report.
          </p>
          <dl className="metric-summary">
            {['accuracy', 'balanced_accuracy', 'macro_f1', 'rest_false_activation_rate'].map(
              (key) => (
                <div key={key}>
                  <dt>{readable(key)}</dt>
                  <dd>
                    {typeof metrics[key] === 'number'
                      ? percentage(metrics[key] as number)
                      : 'Not applicable'}
                  </dd>
                </div>
              ),
            )}
          </dl>
          {perClass.length > 0 && (
            <div className="table-scroll">
              <table className="recording-labels">
                <caption>Performance by gesture</caption>
                <thead>
                  <tr>
                    <th>Gesture</th>
                    <th>Precision</th>
                    <th>Recall</th>
                    <th>F1</th>
                    <th>Test windows</th>
                  </tr>
                </thead>
                <tbody>
                  {perClass.map((row) => (
                    <tr key={row.class_code}>
                      <td>{readable(row.class_code)}</td>
                      <td>{percentage(row.precision)}</td>
                      <td>{percentage(row.recall)}</td>
                      <td>{percentage(row.f1)}</td>
                      <td>{row.support}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      )}
      {objects.length > 0 && (
        <Accordion>
          {objects.map(([key, value]) => (
            <AccordionItem key={key} title={readable(key)}>
              <CodeSnippet type="multi" feedback="Copied" wrapText>
                {JSON.stringify(value, null, 2)}
              </CodeSnippet>
            </AccordionItem>
          ))}
        </Accordion>
      )}
      {counts && (
        <TableContainer
          title="Confusion counts"
          description="Observed windows for each actual and predicted class pair."
        >
          <div
            className="table-scroll"
            role="region"
            aria-label="Confusion counts table"
            tabIndex={0}
          >
            <Table size="md" aria-label="Evaluation confusion counts">
              <TableHead>
                <TableRow>
                  <TableHeader>Actual class</TableHeader>
                  <TableHeader>Predicted class</TableHeader>
                  <TableHeader>Count</TableHeader>
                </TableRow>
              </TableHead>
              <TableBody>
                {counts.map((row) => (
                  <TableRow key={`${row.actual_class}-${row.predicted_class}`}>
                    <TableCell>{readable(row.actual_class)}</TableCell>
                    <TableCell>{readable(row.predicted_class)}</TableCell>
                    <TableCell>{row.count}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </TableContainer>
      )}
    </>
  )
}

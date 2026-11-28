import { Tag } from '@carbon/react'
import { gestureName, percentage, type ResearchMetrics as Metrics } from '../research'

export default function ResearchMetrics({ metrics }: { metrics: Metrics }) {
  return (
    <section aria-label="Evaluation metrics" className="research-metrics">
      <div className="metric-grid">
        {[
          ['Accuracy', metrics.accuracy],
          ['Macro F1', metrics.macro_f1],
          ['Balanced accuracy', metrics.balanced_accuracy],
          ['Rest false activations', metrics.rest_false_activation_rate],
        ].map(([label, value]) => (
          <div className="metric" key={String(label)}>
            <p>{label}</p>
            <strong>{percentage(value as number | null)}</strong>
          </div>
        ))}
      </div>
      <p className="description">
        <Tag type="gray">{metrics.test_windows.toLocaleString()} test windows</Tag>
        Computed by the local evaluator from held-out labelled recordings.
      </p>
      <div className="table-wrap">
        <table>
          <caption>Confusion matrix — actual rows, predicted columns</caption>
          <thead>
            <tr>
              <th scope="col">Actual / predicted</th>
              {metrics.class_order.map((code) => (
                <th key={code} scope="col">
                  {gestureName(code)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {metrics.class_order.map((code, index) => (
              <tr key={code}>
                <th scope="row">{gestureName(code)}</th>
                {metrics.class_order.map((prediction, column) => (
                  <td key={prediction}>{metrics.confusion_matrix[index]?.[column] ?? '—'}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {metrics.per_class?.length ? (
        <div className="table-wrap">
          <table>
            <caption>Recognition by gesture</caption>
            <thead>
              <tr>
                <th scope="col">Gesture</th>
                <th scope="col">Precision</th>
                <th scope="col">Recall</th>
                <th scope="col">F1</th>
                <th scope="col">Test windows</th>
              </tr>
            </thead>
            <tbody>
              {metrics.per_class.map((row) => (
                <tr key={row.class_code}>
                  <th scope="row">{gestureName(row.class_code)}</th>
                  <td>{percentage(row.precision)}</td>
                  <td>{percentage(row.recall)}</td>
                  <td>{percentage(row.f1)}</td>
                  <td>{row.support}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </section>
  )
}

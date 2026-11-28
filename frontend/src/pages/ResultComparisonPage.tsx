import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { InlineLoading, Tag, Tile } from '@carbon/react'
import { getRegistryDetail } from '../services/registry'
import { ApiError, errorMessage } from '../services/http'
import { useAuth } from '../context/AuthContext'
import ErrorNotice from '../components/ErrorNotice'
import type { RegistryDetail } from '../types/cloud'
import { percentage, readable } from '../utils/format'

export default function ResultComparisonPage() {
  const [search] = useSearchParams()
  const key = search.get('ids') ?? ''
  const { expireSession } = useAuth()
  const [results, setResults] = useState<RegistryDetail[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setResults(null)
    setError('')
    const ids = key.split(',')
    if (
      ids.length < 2 ||
      ids.length > 6 ||
      new Set(ids).size !== ids.length ||
      ids.some((id) => !/^[0-9a-f-]{36}$/i.test(id))
    ) {
      setError('Choose between two and six evaluations to compare.')
      return
    }
    void Promise.all(ids.map((id) => getRegistryDetail('results', id, controller.signal)))
      .then((items) => {
        const first = items[0]
        if (
          !first.manifest_sha256 ||
          !first.target_participant_id ||
          items.some(
            (item) =>
              item.manifest_sha256 !== first.manifest_sha256 ||
              item.target_participant_id !== first.target_participant_id,
          )
        )
          throw new Error(
            'These evaluations do not share a verified frozen dataset and target participant. Choose comparable results.',
          )
        if (!controller.signal.aborted) setResults(items)
      })
      .catch((failure) => {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status === 401) expireSession()
        else setError(errorMessage(failure))
      })
    return () => controller.abort()
  }, [key, expireSession])
  return (
    <>
      <Link className="text-link" to="/results">
        Back to results
      </Link>
      <div className="page-heading">
        <div>
          <h1>Compare evaluations</h1>
          <p className="supporting-text">
            Saved metrics on the same frozen dataset and target participant.
          </p>
        </div>
      </div>
      {error ? (
        <ErrorNotice message={error} />
      ) : !results ? (
        <InlineLoading description="Checking comparable evaluations…" />
      ) : (
        <Tile>
          <p className="supporting-text">
            Target: {String(results[0].target_participant_key ?? results[0].target_participant_id)}
          </p>
          {typeof results[0].manifest_id === 'string' && (
            <p className="supporting-text">
              <Link
                className="text-link"
                to={`/datasets/${encodeURIComponent(results[0].manifest_id)}`}
              >
                Open shared frozen dataset
              </Link>
            </p>
          )}
          {results.some((result) => result.source_kind === 'synthetic') && (
            <Tag type="purple">Synthetic engineering demo</Tag>
          )}
          <div className="table-scroll">
            <table className="recording-labels">
              <caption>Evaluation comparison</caption>
              <thead>
                <tr>
                  <th>Model condition</th>
                  <th>Budget per gesture</th>
                  <th>Accuracy</th>
                  <th>Macro F1</th>
                  <th>Rest false activation</th>
                  <th>Model</th>
                </tr>
              </thead>
              <tbody>
                {results.map((result) => (
                  <tr key={String(result.id)}>
                    <td>
                      {String(result.family).toUpperCase()} · {readable(String(result.condition))}
                    </td>
                    <td>{typeof result.budget === 'number' ? result.budget : 'Not recorded'}</td>
                    <td>
                      {percentage(typeof result.accuracy === 'number' ? result.accuracy : null)}
                    </td>
                    <td>
                      {percentage(typeof result.macro_f1 === 'number' ? result.macro_f1 : null)}
                    </td>
                    <td>
                      {percentage(
                        typeof result.rest_false_activation_rate === 'number'
                          ? result.rest_false_activation_rate
                          : null,
                      )}
                    </td>
                    <td>
                      <Link
                        className="text-link"
                        to={`/models/${encodeURIComponent(String(result.model_id))}`}
                      >
                        Open model
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="supporting-text">
            This is a comparison for one target participant. It does not establish a
            population-level improvement or independent-session robustness.
          </p>
        </Tile>
      )}
    </>
  )
}

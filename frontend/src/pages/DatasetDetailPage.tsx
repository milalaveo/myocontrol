import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { InlineLoading, Tag, Tile } from '@carbon/react'
import { ApiError, errorMessage, requestJson } from '../services/http'
import { useAuth } from '../context/AuthContext'
import ErrorNotice from '../components/ErrorNotice'
import { readable } from '../utils/format'

type DatasetSnapshot = {
  id: string
  local_id: string
  sha256: string
  snapshot: {
    name: string
    source_kind: string
    participant_key: string
    sample_rate_hz: number
    classes: string[]
    protocol_version: string
    members: {
      recording_id: string
      participant_key: string
      gesture: string
      role: string
      repetition: number
      source_start_sample: number
      source_end_sample: number
      sha256: string
    }[]
  }
}

export default function DatasetDetailPage() {
  const { id = '' } = useParams()
  const { expireSession } = useAuth()
  const [data, setData] = useState<DatasetSnapshot | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setData(null)
    setError('')
    void requestJson<DatasetSnapshot>(`cloud/v1/datasets/${encodeURIComponent(id)}`, {
      signal: controller.signal,
    })
      .then((snapshot) => {
        if (!controller.signal.aborted) setData(snapshot)
      })
      .catch((failure) => {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status === 401) expireSession()
        else setError(errorMessage(failure))
      })
    return () => controller.abort()
  }, [id, expireSession])
  return (
    <>
      <Link className="text-link" to="/results">
        Back to results
      </Link>
      <div className="page-heading">
        <div>
          <h1>Frozen dataset</h1>
          <p className="supporting-text">Exact input membership retained with the experiment.</p>
        </div>
      </div>
      {error ? (
        <ErrorNotice message={error} />
      ) : !data ? (
        <InlineLoading description="Loading dataset membership…" />
      ) : (
        <Tile>
          <h2>{data.snapshot.name}</h2>
          <Tag type={data.snapshot.source_kind === 'synthetic' ? 'purple' : 'gray'}>
            {data.snapshot.source_kind === 'synthetic'
              ? 'Synthetic demo'
              : readable(data.snapshot.source_kind)}
          </Tag>
          <Tag type="green">Frozen snapshot</Tag>
          <p className="supporting-text">
            Target: {data.snapshot.participant_key} ·{' '}
            {data.snapshot.classes.map(readable).join(', ')} · {data.snapshot.sample_rate_hz} Hz
          </p>
          <p className="supporting-text">
            Source, calibration and test roles were assigned before window extraction. This snapshot
            does not include raw signals.
          </p>
          <div className="table-scroll">
            <table className="recording-labels">
              <caption>Recording membership</caption>
              <thead>
                <tr>
                  <th>Participant</th>
                  <th>Gesture</th>
                  <th>Role</th>
                  <th>Repetition</th>
                  <th>Signal duration</th>
                </tr>
              </thead>
              <tbody>
                {data.snapshot.members.map((member) => (
                  <tr key={member.recording_id}>
                    <td>{member.participant_key}</td>
                    <td>{readable(member.gesture)}</td>
                    <td>{readable(member.role)}</td>
                    <td>{member.repetition}</td>
                    <td>
                      {(
                        (member.source_end_sample - member.source_start_sample) /
                        data.snapshot.sample_rate_hz
                      ).toFixed(2)}{' '}
                      s
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <details className="dataset-integrity">
            <summary>Reproducibility details</summary>
            <p className="identifier">SHA-256: {data.sha256}</p>
            <p className="supporting-text">Protocol: {data.snapshot.protocol_version}</p>
            <a
              className="text-link"
              href={`/api/cloud/v1/datasets/${encodeURIComponent(id)}`}
              target="_blank"
              rel="noreferrer"
            >
              Open original snapshot JSON
            </a>
          </details>
        </Tile>
      )}
    </>
  )
}

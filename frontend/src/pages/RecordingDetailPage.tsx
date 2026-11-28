import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { InlineLoading, Tag, Tile } from '@carbon/react'
import RecordingChart from '../components/RecordingChart'
import ErrorNotice from '../components/ErrorNotice'
import { recordingDetail, recordingPreview } from '../services/recordings'
import { ApiError, errorMessage } from '../services/http'
import { useAuth } from '../context/AuthContext'
import type { LabelledInterval, RecordingPreview } from '../types/cloud'

export default function RecordingDetailPage() {
  const { id = '' } = useParams()
  const { expireSession } = useAuth()
  const [data, setData] = useState<{
    preview: RecordingPreview
    segments: LabelledInterval[]
  } | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    setData(null)
    setError('')
    void Promise.all([
      recordingPreview(id, controller.signal),
      recordingDetail(id, controller.signal),
    ])
      .then(([preview, detail]) => {
        if (!controller.signal.aborted) setData({ preview, segments: detail.segments })
      })
      .catch((failure) => {
        if (controller.signal.aborted) return
        if (failure instanceof ApiError && failure.status === 401) expireSession()
        else setError(errorMessage(failure))
      })
    return () => controller.abort()
  }, [id, expireSession])
  const row = data?.preview.recording
  return (
    <>
      <Link className="text-link" to="/recordings">
        Back to recordings
      </Link>
      <div className="page-heading">
        <div>
          <h1>Recording visualization</h1>
          <p className="supporting-text">Original signal and supplied gesture labels.</p>
        </div>
      </div>
      {error ? (
        <ErrorNotice message={error} />
      ) : !data || !row ? (
        <InlineLoading description="Loading signal and labels…" />
      ) : (
        <Tile>
          <h2>{row.source_participant_key}</h2>
          <p className="supporting-text">
            {row.source_name} · {row.channel_map.length} channels · {row.sample_rate_hz} Hz ·{' '}
            {(row.available_end_sample / row.sample_rate_hz).toFixed(2)} s available
          </p>
          <Tag type={row.completeness === 'complete' ? 'green' : 'gray'}>
            {row.completeness === 'complete'
              ? 'Upload complete'
              : 'Upload completeness not confirmed'}
          </Tag>
          <Tag type="gray">Capture: {row.original_recording_status ?? 'unknown'}</Tag>
          {row.source_kind === 'synthetic' && <Tag type="purple">Synthetic demo</Tag>}
          <RecordingChart preview={data.preview} segments={data.segments} />
        </Tile>
      )}
    </>
  )
}

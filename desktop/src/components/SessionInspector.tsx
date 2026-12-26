import { useEffect, useState } from 'react'
import { Button, InlineLoading, InlineNotification, Modal, Tag } from '@carbon/react'
import RecordingWaveform, { type RecordingDetail } from './RecordingWaveform'
import { gestureName } from '../research'

type SessionDetail = {
  session: {
    id: string
    name?: string
    participant_key: string
    status: string
    placement_note?: string
  }
  recordings: RecordingDetail[]
  display_note: string
}
const labelColors: Record<string, string> = {
  rest: '#e0e0e0',
  fist: '#d0e2ff',
  finger_spread: '#d9fbfb',
  wrist_flexion: '#f6c0cb',
  wrist_extension: '#d4bbff',
}

export default function SessionInspector({
  sessionId,
  onClose,
}: {
  sessionId: string
  onClose: () => void
}) {
  const [detail, setDetail] = useState<SessionDetail | null>(null)
  const [selected, setSelected] = useState('')
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    let current = true
    setDetail(null)
    setError('')
    void window.myocontrol
      .request<SessionDetail>('session_detail', {
        session_id: sessionId,
        max_points_per_recording: 500,
      })
      .then((next) => {
        if (current) {
          setDetail(next)
          setSelected(next.recordings[0]?.recording.id ?? '')
        }
      })
      .catch((failure: unknown) => {
        if (current)
          setError(failure instanceof Error ? failure.message : 'Could not open this session')
      })
    return () => {
      current = false
    }
  }, [sessionId, attempt])
  const current = detail?.recordings.find((item) => item.recording.id === selected)
  return (
    <Modal
      open
      passiveModal
      size="lg"
      modalHeading="Session visualization"
      onRequestClose={onClose}
    >
      {error ? (
        <>
          <InlineNotification
            kind="error"
            title="Session unavailable"
            subtitle={error}
            hideCloseButton
          />
          <Button kind="tertiary" size="sm" onClick={() => setAttempt((value) => value + 1)}>
            Retry session
          </Button>
        </>
      ) : !detail ? (
        <InlineLoading description="Loading session recordings and labels…" />
      ) : (
        <div className="session-inspector">
          <h3>{detail.session.name ?? detail.session.participant_key}</h3>
          <p className="description">
            {detail.session.participant_key} · {detail.session.status} · {detail.recordings.length}{' '}
            recordings
          </p>
          {detail.session.placement_note && (
            <p className="description">Placement: {detail.session.placement_note}</p>
          )}
          <p className="description">
            Each block is a separate recording in session order. Labels come from the saved
            protocol. Gaps between recordings are not drawn as continuous signal.
          </p>
          <div className="session-label-sequence" aria-label="Session recording labels">
            {detail.recordings.map((item, index) => (
              <button
                type="button"
                key={item.recording.id}
                aria-pressed={selected === item.recording.id}
                onClick={() => setSelected(item.recording.id)}
                style={{ background: labelColors[item.segments[0]?.gesture] ?? '#e8daff' }}
              >
                <span>
                  {index + 1}.{' '}
                  {item.segments.length
                    ? item.segments.map((segment) => gestureName(segment.gesture)).join(', ')
                    : 'Unlabelled'}
                </span>
                <small>
                  {gestureName(item.segments[0]?.role ?? 'unassigned')} · repetition{' '}
                  {item.segments[0]?.repetition ?? 'unknown'}
                </small>
              </button>
            ))}
          </div>
          {current && (
            <section className="session-selected-recording" aria-label="Selected session recording">
              <h3>
                {current.segments.length
                  ? current.segments.map((segment) => gestureName(segment.gesture)).join(', ')
                  : 'Unlabelled recording'}
              </h3>
              <p className="description">
                <Tag
                  type={current.recording.metadata.source_kind === 'synthetic' ? 'purple' : 'gray'}
                >
                  {current.recording.metadata.source_kind === 'synthetic'
                    ? 'Synthetic demo'
                    : current.recording.metadata.source_kind}
                </Tag>
                {(current.recording.sample_count / current.signal.sample_rate_hz).toFixed(2)}{' '}
                seconds · {current.signal.sample_rate_hz} Hz
              </p>
              {current.signal.samples.length ? (
                <RecordingWaveform key={current.recording.id} detail={current} />
              ) : (
                <p>No samples were captured for this recording.</p>
              )}
            </section>
          )}
          {!detail.recordings.length && (
            <p className="empty">This session has no captured recordings.</p>
          )}
        </div>
      )}
    </Modal>
  )
}

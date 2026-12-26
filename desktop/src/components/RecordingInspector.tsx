import { useEffect, useState } from 'react'
import { Button, InlineLoading, InlineNotification, Modal, Tag } from '@carbon/react'
import RecordingWaveform, { type RecordingDetail } from './RecordingWaveform'
import SessionInspector from './SessionInspector'
import { gestureName } from '../research'
import type { Recording } from '../types'

type Detail = RecordingDetail
const segmentColors: Record<string, string> = {
  rest: '#e0e0e0',
  fist: '#d0e2ff',
  finger_spread: '#d9fbfb',
  wrist_flexion: '#f6c0cb',
  wrist_extension: '#d4bbff',
}

export default function RecordingInspector({
  recording,
  onClose,
  onChanged,
  disabled = false,
}: {
  recording: Recording
  onClose: () => void
  onChanged?: () => Promise<void>
  disabled?: boolean
}) {
  const [detail, setDetail] = useState<Detail | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [sessionId, setSessionId] = useState<string | null>(null)
  const [splitting, setSplitting] = useState(false)
  const [derivedCount, setDerivedCount] = useState<number | null>(null)
  useEffect(() => {
    let current = true
    setDetail(null)
    setError('')
    void window.myocontrol
      .request<Detail>('recording_detail', { recording_id: recording.id, max_points: 1000 })
      .then((value) => {
        if (current) setDetail(value)
      })
      .catch((failure: unknown) => {
        if (current)
          setError(failure instanceof Error ? failure.message : 'Could not open this recording')
      })
    return () => {
      current = false
    }
  }, [recording.id, attempt])
  const total = recording.sample_count
  if (sessionId)
    return <SessionInspector sessionId={sessionId} onClose={() => setSessionId(null)} />
  return (
    <Modal
      open
      passiveModal
      size="lg"
      modalHeading="Recording visualization"
      onRequestClose={onClose}
    >
      <div className="recording-inspector">
        <p className="description">
          {recording.participant_key} · {new Date(recording.created_at).toLocaleString()}
        </p>
        <p className="description">
          <Tag type={recording.metadata.source_kind === 'synthetic' ? 'purple' : 'gray'}>
            {recording.metadata.source_kind === 'synthetic'
              ? 'Synthetic demo'
              : recording.metadata.source_kind}
          </Tag>
          {(total / recording.metadata.sample_rate_hz).toFixed(2)} seconds ·{' '}
          {recording.metadata.channel_map.length} channels · {recording.metadata.sample_rate_hz} Hz
          · {recording.metadata.units}
        </p>
        {error ? (
          <>
            <InlineNotification
              kind="error"
              title="Recording unavailable"
              subtitle={error}
              hideCloseButton
            />
            <Button kind="tertiary" size="sm" onClick={() => setAttempt((value) => value + 1)}>
              Retry recording
            </Button>
          </>
        ) : !detail ? (
          <InlineLoading description="Loading signal and labels…" />
        ) : (
          <>
            {detail.recording.session_id && (
              <Button
                kind="tertiary"
                size="sm"
                onClick={() => setSessionId(detail.recording.session_id!)}
              >
                View whole session
              </Button>
            )}
            <RecordingWaveform detail={detail} />
            {detail.segments.length > 1 && (
              <div className="research-review">
                <p>
                  Create whole labelled repetitions from this continuous recording. Only annotated
                  intervals lasting 2–30 seconds are eligible. Original samples and coordinates
                  remain preserved.
                </p>
                <Button
                  size="sm"
                  kind="tertiary"
                  disabled={disabled || splitting || recording.status !== 'completed'}
                  onClick={() => {
                    setSplitting(true)
                    setError('')
                    void window.myocontrol
                      .request<{ recordings: Recording[] }>('split_recording', {
                        recording_id: recording.id,
                      })
                      .then(async (value) => {
                        setDerivedCount(value.recordings.length)
                        await onChanged?.()
                      })
                      .catch((failure: unknown) =>
                        setError(
                          failure instanceof Error
                            ? failure.message
                            : 'Could not create repetitions',
                        ),
                      )
                      .finally(() => setSplitting(false))
                  }}
                >
                  Create labelled repetitions
                </Button>
                {splitting && <InlineLoading description="Creating derived recordings…" />}
                {derivedCount !== null && (
                  <p role="status">
                    {derivedCount} labelled repetitions saved in Recordings. Choose separate
                    repetitions for calibration and test in Experiments.
                  </p>
                )}
              </div>
            )}
            <h3>Recorded labels</h3>
            <p className="description">
              Labels describe the recorded protocol, not model predictions. Grey space without a
              label remains unlabelled.
            </p>
            <div className="recording-label-timeline" aria-label="Gesture label timeline">
              {detail.segments.map((segment, index) => (
                <div
                  key={index}
                  style={{
                    left: `${(segment.start_sample / total) * 100}%`,
                    width: `${((segment.end_sample - segment.start_sample) / total) * 100}%`,
                    background: segmentColors[segment.gesture] ?? '#e8daff',
                  }}
                  title={`${gestureName(segment.gesture)} · ${(segment.start_sample / recording.metadata.sample_rate_hz).toFixed(2)}–${(segment.end_sample / recording.metadata.sample_rate_hz).toFixed(2)} seconds`}
                >
                  <span>{gestureName(segment.gesture)}</span>
                </div>
              ))}
            </div>
            {detail.segments.length ? (
              <div className="table-wrap">
                <table>
                  <caption>Labelled intervals</caption>
                  <thead>
                    <tr>
                      <th scope="col">Gesture</th>
                      <th scope="col">Start</th>
                      <th scope="col">End</th>
                      <th scope="col">Repetition</th>
                      <th scope="col">Dataset role</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.segments.map((segment, index) => (
                      <tr key={index}>
                        <td>{gestureName(segment.gesture)}</td>
                        <td>
                          {(segment.start_sample / recording.metadata.sample_rate_hz).toFixed(2)} s
                        </td>
                        <td>
                          {(segment.end_sample / recording.metadata.sample_rate_hz).toFixed(2)} s
                        </td>
                        <td>{segment.repetition ?? 'Not specified'}</td>
                        <td>{segment.role ? gestureName(segment.role) : 'Not assigned'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="empty">No gesture labels are stored for this recording.</p>
            )}
          </>
        )}
      </div>
    </Modal>
  )
}

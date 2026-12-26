import { useEffect, useState } from 'react'
import {
  Button,
  Form,
  InlineNotification,
  InlineLoading,
  Select,
  SelectItem,
  Tag,
  TextInput,
  Tile,
} from '@carbon/react'
import { Recording as RecordingIcon, Stop } from '@carbon/icons-react'
import { gestureName } from '../research'
import type { Recording } from '../types'
import RecordingWaveform, { type RecordingDetail } from './RecordingWaveform'

type GuidedSession = {
  id: string
  test_only?: boolean
  status: string
  phase: string
  gesture: string | null
  role: string | null
  repetition: number
  step: number
  total_steps: number
  remaining_seconds: number
  recording_ids: string[]
  dataset_id?: string | null
  message: string
  participant_key?: string
  calibration_recording_ids?: string[]
  test_recording_ids?: string[]
  attempt_recording_ids?: string[]
  rejected_recording_ids?: string[]
  review_recording_id?: string | null
  review_can_accept?: boolean
  attempt?: number
}
type Props = {
  testOnly?: boolean
  address: string
  participant: string
  channels: number
  rate: number
  disabled: boolean
  onAction: (operation: () => Promise<unknown>) => Promise<void>
  onComplete: (datasetId?: string) => void
  recordings?: Recording[]
  onInspect?: (recording: Recording) => void
}

export default function GuidedCalibration({
  testOnly = false,
  address,
  participant,
  channels,
  rate,
  disabled,
  onAction,
  onComplete,
  recordings = [],
  onInspect,
}: Props) {
  const [budget, setBudget] = useState('1')
  const [placement, setPlacement] = useState('')
  const [session, setSession] = useState<GuidedSession | null>(null)
  const [error, setError] = useState('')
  const [review, setReview] = useState<RecordingDetail | null>(null)
  const [reviewLoading, setReviewLoading] = useState(false)
  const [reviewError, setReviewError] = useState('')
  const [reviewSubmitting, setReviewSubmitting] = useState(false)
  const [submittedReview, setSubmittedReview] = useState('')
  useEffect(() => {
    let current = true
    void window.myocontrol
      .request<GuidedSession | null>('guided_calibration_status')
      .then((value) => {
        if (current)
          setSession(
            value &&
              !!value.test_only === testOnly &&
              (!testOnly ||
                (value.participant_key === participant.trim() && value.status === 'running'))
              ? value
              : null,
          )
      })
      .catch((failure: unknown) => {
        if (current)
          setError(
            failure instanceof Error ? failure.message : 'Could not read the calibration session',
          )
      })
    const unsubscribe = window.myocontrol.subscribe((event) => {
      if (event.event === 'calibration') {
        const next = event.data as GuidedSession
        if (!!next.test_only === testOnly) setSession(next)
      }
    })
    return () => {
      current = false
      unsubscribe()
    }
  }, [])
  const pendingId =
    session?.status === 'running' && session.phase === 'review' ? session.review_recording_id : null
  useEffect(() => {
    let current = true
    setReview(null)
    setReviewError('')
    setReviewLoading(!!pendingId)
    if (pendingId)
      void window.myocontrol
        .request<RecordingDetail>('recording_detail', { recording_id: pendingId, max_points: 600 })
        .then((value) => {
          if (current) setReview(value)
        })
        .catch((failure: unknown) => {
          if (current)
            setReviewError(
              failure instanceof Error ? failure.message : 'Could not load this recording',
            )
        })
        .finally(() => {
          if (current) setReviewLoading(false)
        })
    return () => {
      current = false
    }
  }, [pendingId])
  const decide = (action: 'accept' | 'retry') => {
    if (!pendingId) return
    const id = pendingId
    void onAction(async () => {
      setReviewSubmitting(true)
      setError('')
      try {
        await window.myocontrol.request('review_guided_repetition', { recording_id: id, action })
        setSubmittedReview(id)
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : 'Could not save the review decision')
      } finally {
        setReviewSubmitting(false)
      }
    })
  }
  const running = session?.status === 'running'
  const compatible = channels === 4 && rate === 1000
  return (
    <Tile className="guided-calibration">
      <h2>{testOnly ? 'Record a test session' : 'Record a guided session'}</h2>
      <p className="description">
        {testOnly
          ? 'Record two test repetitions for each of the five gestures. No calibration or model training.'
          : 'Follow the five gesture prompts. Calibration and test repetitions are saved separately.'}
      </p>
      {error && (
        <InlineNotification
          kind="error"
          title="Calibration unavailable"
          subtitle={error}
          onCloseButtonClick={() => setError('')}
        />
      )}
      {running ? (
        <div className="calibration-prompt" aria-live="polite" aria-atomic="true">
          <Tag type="blue">{session.role === 'test' ? 'Held-out test' : 'Calibration'}</Tag>
          <h3>
            {session.phase === 'review'
              ? `Review ${session.gesture ? gestureName(session.gesture) : 'recording'}`
              : session.phase === 'rest'
                ? 'Relax your hand'
                : session.gesture
                  ? `${session.phase === 'prepare' ? 'Prepare for' : 'Hold'} ${gestureName(session.gesture)}`
                  : 'Prepare'}
          </h3>
          {session.phase !== 'review' && (
            <p className="calibration-countdown" role="timer" aria-live="off">
              {Math.ceil(session.remaining_seconds)} s
            </p>
          )}
          <p>{session.message}</p>
          <progress
            aria-label="Accepted recording steps"
            value={
              (session.calibration_recording_ids?.length ?? 0) +
              (session.test_recording_ids?.length ?? 0)
            }
            max={session.total_steps}
          />
          {session.participant_key && <p>Participant: {session.participant_key}</p>}
          <p>
            Step {session.step} of {session.total_steps} · repetition {session.repetition}
            {session.attempt && session.attempt > 1 ? ` · attempt ${session.attempt}` : ''}
          </p>
          {pendingId && (
            <div className="guided-attempt-review" aria-label="Review current repetition">
              {reviewLoading && <InlineLoading description="Loading recorded signal…" />}
              {reviewError && <p role="alert">{reviewError}</p>}
              {review && review.signal.samples.length > 0 && <RecordingWaveform detail={review} />}
              {review && (
                <p>
                  {review.recording.sample_count} samples · {review.recording.status}
                </p>
              )}
              <p>
                Accept a completed repetition to continue, or record the same gesture again.
                Rejected attempts stay in Recordings and are excluded from this dataset.
              </p>
              <div className="personalisation-actions">
                <Button
                  size="sm"
                  disabled={
                    !session.review_can_accept || reviewSubmitting || submittedReview === pendingId
                  }
                  onClick={() => decide('accept')}
                >
                  Accept recording
                </Button>
                <Button
                  kind="tertiary"
                  size="sm"
                  disabled={reviewSubmitting || submittedReview === pendingId}
                  onClick={() => decide('retry')}
                >
                  Record again
                </Button>
              </div>
            </div>
          )}
          <Button
            size="sm"
            kind="danger"
            renderIcon={Stop}
            onClick={() => void onAction(() => window.myocontrol.request('stop'))}
          >
            Stop guided session
          </Button>
        </div>
      ) : !session ? (
        <Form
          onSubmit={(event) => {
            event.preventDefault()
            void onAction(async () => {
              setError('')
              const next = await window.myocontrol.request<GuidedSession>(
                'start_guided_calibration',
                {
                  address,
                  participant_key: participant,
                  channels: Array.from({ length: channels }, (_, index) => index),
                  budget: Number(budget),
                  test_only: testOnly,
                  test_repetitions: 2,
                  duration_seconds: 6,
                  rest_seconds: 3,
                  prepare_seconds: 3,
                  placement_note: placement.trim(),
                  review_each_repetition: true,
                },
              )
              setSession(next)
            })
          }}
        >
          {!testOnly && (
            <Select
              id="guided-budget"
              labelText="New calibration repetitions per gesture"
              value={budget}
              disabled={disabled}
              onChange={(event) => setBudget(event.target.value)}
            >
              {[1, 2, 3].map((count) => (
                <SelectItem
                  key={count}
                  value={String(count)}
                  text={`${count} calibration + 2 test repetitions per gesture`}
                />
              ))}
            </Select>
          )}
          <TextInput
            id="guided-placement"
            labelText="Electrode placement / session note"
            helperText="Use a placement code or describe sensor positions without personal details."
            value={placement}
            maxLength={500}
            required
            disabled={disabled}
            onChange={(event) => setPlacement(event.target.value)}
          />
          {!compatible && (
            <p className="description">
              Use four physical channels at 1000 Hz above before starting.
            </p>
          )}
          <p className="description">
            Participant: {participant.trim() || 'not set'} · {channels} channels · {rate} Hz. Hold
            each pose for six seconds; preparation and rest take three seconds each.
            {5 * ((testOnly ? 0 : Number(budget)) + 2)} accepted recordings, about{' '}
            {Math.ceil((5 * ((testOnly ? 0 : Number(budget)) + 2) * 12) / 60)} minutes plus
            connection time.
          </p>
          <Button
            size="sm"
            type="submit"
            renderIcon={RecordingIcon}
            disabled={
              disabled || !compatible || !address.trim() || !participant.trim() || !placement.trim()
            }
          >
            Start guided recording
          </Button>
        </Form>
      ) : null}
      {session && !running && (
        <div className="calibration-session-outcome" role="status">
          <Tag type={session.status === 'completed' ? 'green' : 'red'}>{session.status}</Tag>
          <p>{session.message}</p>
          <p>
            {(session.attempt_recording_ids ?? session.recording_ids).length} recordings saved.{' '}
            {(session.calibration_recording_ids?.length ?? 0) +
              (session.test_recording_ids?.length ?? 0)}{' '}
            accepted for the dataset.{' '}
            {session.status !== 'completed' &&
              'This session did not complete; review its recordings before starting again.'}
          </p>
          {session.recording_ids.length > 0 && (
            <div className="table-wrap guided-recording-review">
              <table>
                <caption>Saved repetitions from this session</caption>
                <thead>
                  <tr>
                    <th scope="col">Gesture</th>
                    <th scope="col">Role</th>
                    <th scope="col">Status</th>
                    <th scope="col">Review</th>
                  </tr>
                </thead>
                <tbody>
                  {(session.attempt_recording_ids ?? session.recording_ids).map((id) => {
                    const row = recordings.find((item) => item.id === id)
                    const role = session.test_recording_ids?.includes(id)
                      ? 'Test'
                      : session.calibration_recording_ids?.includes(id)
                        ? 'Calibration'
                        : row?.dataset_role
                    return (
                      <tr key={id}>
                        <td>{row?.gesture ? gestureName(row.gesture) : 'Loading recording…'}</td>
                        <td>{role ?? 'Not registered'}</td>
                        <td>
                          {session.rejected_recording_ids?.includes(id)
                            ? 'Rejected attempt'
                            : (row?.status ?? 'Loading')}
                        </td>
                        <td>
                          <Button
                            kind="ghost"
                            size="sm"
                            disabled={!row || !onInspect || disabled}
                            onClick={() => {
                              if (row) onInspect?.(row)
                            }}
                          >
                            Visualise
                          </Button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {session.status === 'completed' && session.dataset_id && (
            <Button
              kind="tertiary"
              size="sm"
              onClick={() => onComplete(session.dataset_id ?? undefined)}
            >
              {testOnly ? 'Use this test session' : 'Use saved calibration dataset'}
            </Button>
          )}
          <Button
            kind="ghost"
            size="sm"
            disabled={disabled}
            onClick={() => {
              setSession(null)
              setError('')
            }}
          >
            Record a new session
          </Button>
          <p className="description">
            Previous recordings stay in Recordings. Review decisions are saved before the next
            repetition.
          </p>
        </div>
      )}
    </Tile>
  )
}

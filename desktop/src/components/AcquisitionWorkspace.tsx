import ModelPaths, { type LearningPath } from './ModelPaths'
import HelpTip from './HelpTip'
import RestReferenceControls from './RestReferenceControls'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import {
  Accordion,
  AccordionItem,
  Button,
  ContentSwitcher,
  InlineLoading,
  InlineNotification,
  NumberInput,
  Select,
  SelectItem,
  Switch,
  Tag,
  TextInput,
  Tile,
  Toggle,
} from '@carbon/react'
import { Play, Recording as RecordingIcon, Stop } from '@carbon/icons-react'
import type { Recording, Signal, Status } from '../types'
import SignalChart from './SignalChart'
import SensorPicker from './SensorPicker'
import RecordingWaveform, { type RecordingDetail } from './RecordingWaveform'
import { readLibraryPages } from '../library-pages'
import './acquisition.scss'

const HandScene = lazy(() => import('./HandScene'))
type Prediction = { gesture: string; processing_ms: number } | null
type LiveStatus = Status & { recording_active?: boolean; recording_draft_id?: string | null }
export type AcquisitionMode = 'record' | 'recognition'
export type AcquisitionWorkspaceProps = {
  mode: AcquisitionMode
  onModeChange: (mode: AcquisitionMode) => void
  replay?: boolean
  onExitReplay?: () => void
  status: Status | null
  signal: Signal | null
  prediction: Prediction
  participant: string
  onParticipantChange: (participant: string) => void
  address: string
  onAddressChange: (address: string) => void
  channels: number
  onChannelsChange: (channels: number) => void
  rate: string
  onRateChange: (rate: string) => void
  duration: number
  onDurationChange: (duration: number) => void
  busy: boolean
  disabled?: boolean
  onAction: (operation: () => Promise<unknown>) => Promise<void>
  onChooseModel: () => void
  onDraftSaved?: (recording: Recording) => void
  onLearn?: (path: LearningPath) => void
  onOpenRecordings?: () => void
}

const working = (status: Status | null) =>
  !!status && ['connecting', 'running', 'paused', 'stopping'].includes(status.state)
const errorMessage = (error: unknown) =>
  error instanceof Error ? error.message : 'The recording could not be opened'

function Monitor({
  status,
  signal,
  channels,
}: Pick<AcquisitionWorkspaceProps, 'status' | 'signal'> & { channels?: number }) {
  return (
    <Tile className="acquisition-monitor">
      <div className="section-heading">
        <div>
          <h2>
            Signal monitor{' '}
            <HelpTip label="What do the four channels show?">
              A1 to A4 show the four physical EMG inputs. Look for changes when you move. These
              graphs do not by themselves confirm good electrode contact or recognition accuracy.
            </HelpTip>
          </h2>
          <p className="description">
            {signal
              ? `${signal.channel_map.length} channels · ${signal.sample_rate_hz} Hz · ${status?.metadata?.units ?? 'source units'}`
              : 'Waiting for signal data.'}
          </p>
        </div>
        <Tag type={status?.metadata?.source_kind === 'synthetic' ? 'purple' : 'gray'}>
          {status?.metadata?.source_kind ?? 'No source'}
        </Tag>
      </div>
      <SignalChart
        signal={signal}
        channelMap={
          signal?.channel_map ??
          Array.from(
            {
              length:
                channels ?? status?.metadata?.channel_map.length ?? status?.model?.channels ?? 4,
            },
            (_, index) => index,
          )
        }
      />
      <div className="acquisition-monitor__footer">
        <span role="status">{status?.message ?? 'Waiting for local runtime'}</span>
        <span>{(signal?.sample_count ?? status?.sample_count ?? 0).toLocaleString()} samples</span>
      </div>
    </Tile>
  )
}

function RecognitionPreview({
  status,
  prediction,
}: Pick<AcquisitionWorkspaceProps, 'status' | 'prediction'>) {
  const [lastPrediction, setLastPrediction] = useState(0)
  const [now, setNow] = useState(Date.now())
  useEffect(() => {
    setLastPrediction(prediction ? Date.now() : 0)
  }, [prediction])
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 500)
    return () => window.clearInterval(timer)
  }, [])
  const running = status?.state === 'running' && ['live', 'replay'].includes(status.mode ?? '')
  const fresh = running && prediction && now - lastPrediction < 2000
  const gesture = fresh ? prediction.gesture : 'rest'
  return (
    <Tile className="acquisition-recognition">
      <div className="section-heading">
        <h2>Recognized gesture</h2>
        <HelpTip label="How does the hand move?">
          The hand displays the model prediction, not a direct measurement of your fingers. When
          recognition stops, it returns to a neutral pose.
        </HelpTip>
        <Tag type="blue">Local inference</Tag>
      </div>
      <p className="acquisition-recognition__gesture" aria-live="polite">
        {fresh
          ? prediction.gesture.replaceAll('_', ' ')
          : running
            ? 'Waiting for fresh data'
            : 'No live prediction'}
      </p>
      <Suspense fallback={<InlineLoading description="Loading hand preview…" />}>
        <HandScene gesture={gesture} />
      </Suspense>
      <p className="description">
        {status?.recognition ?? 'Choose a model to recognize gestures.'}
        {fresh ? ` · ${prediction.processing_ms.toFixed(2)} ms processing` : ''}
      </p>
    </Tile>
  )
}

type ReplayWorkspaceProps = Pick<
  AcquisitionWorkspaceProps,
  'status' | 'signal' | 'prediction' | 'busy' | 'onAction'
> & { onExit?: () => void; onChooseModel?: () => void }
export function ReplayWorkspace({
  status,
  signal,
  prediction,
  busy,
  onAction,
  onExit,
  onChooseModel,
}: ReplayWorkspaceProps) {
  const [showHand, setShowHand] = useState(false)
  const active = working(status) && status?.mode === 'replay'
  return (
    <section className="acquisition-workspace acquisition-replay" aria-label="Recording replay">
      <div className="acquisition-toolbar">
        <div>
          <h2>Replay a saved recording</h2>
          <p className="description">
            Playback reads the saved signal. The original recording stays unchanged.
          </p>
        </div>
        {onExit && (
          <Button size="sm" kind="ghost" disabled={active || busy} onClick={onExit}>
            Back to recordings
          </Button>
        )}
      </div>
      <div className="acquisition-replay__controls">
        {!active && status?.mode === 'replay' && status.recording_id && (
          <Button
            size="sm"
            renderIcon={Play}
            disabled={busy}
            onClick={() =>
              void onAction(() =>
                window.myocontrol.request('start_replay', { recording_id: status.recording_id }),
              )
            }
          >
            Replay again
          </Button>
        )}
        {onChooseModel && (
          <Button size="sm" kind="tertiary" disabled={active || busy} onClick={onChooseModel}>
            Choose model
          </Button>
        )}
        <Button
          size="sm"
          kind="secondary"
          disabled={!active || busy || status?.state === 'stopping'}
          onClick={() =>
            void onAction(() =>
              window.myocontrol.request(status?.state === 'paused' ? 'resume' : 'pause'),
            )
          }
        >
          {status?.state === 'paused' ? 'Resume' : 'Pause'}
        </Button>
        <Button
          size="sm"
          kind="danger"
          renderIcon={Stop}
          disabled={!active || busy || status?.state === 'stopping'}
          onClick={() => void onAction(() => window.myocontrol.request('stop'))}
        >
          Stop replay
        </Button>
        <Toggle
          id="replay-hand"
          labelText="Gesture preview"
          labelA="Off"
          labelB="On"
          toggled={showHand}
          disabled={!status?.model}
          onToggle={setShowHand}
        />
      </div>
      {!status?.model && (
        <p className="description">
          A compatible model is required for a gesture preview. Signal playback works without one.
        </p>
      )}
      <div
        className={`acquisition-visuals ${showHand && status?.model ? 'acquisition-visuals--recognition' : ''}`}
      >
        <Monitor status={status} signal={signal} />
        {showHand && status?.model && (
          <RecognitionPreview status={status} prediction={prediction} />
        )}
      </div>
    </section>
  )
}

function DraftReview({
  draft,
  onAction,
  onSaved,
  onDiscarded,
  disabled,
}: {
  draft: Recording
  onAction: AcquisitionWorkspaceProps['onAction']
  onSaved: (recording: Recording) => void
  onDiscarded: () => void
  disabled: boolean
}) {
  const [preview, setPreview] = useState<RecordingDetail | null>(null)
  const [error, setError] = useState('')
  const [attempt, setAttempt] = useState(0)
  const [confirmDiscard, setConfirmDiscard] = useState(false)
  const [name, setName] = useState(
    draft.display_name ??
      `${draft.participant_key} · ${new Date(draft.created_at).toLocaleString()}`,
  )
  useEffect(() => {
    setName(
      draft.display_name ??
        `${draft.participant_key} · ${new Date(draft.created_at).toLocaleString()}`,
    )
  }, [draft.id, draft.display_name, draft.participant_key, draft.created_at])
  useEffect(() => {
    let current = true
    setPreview(null)
    setError('')
    setConfirmDiscard(false)
    void window.myocontrol
      .request<RecordingDetail>('recording_detail', { recording_id: draft.id, max_points: 1000 })
      .then((value) => {
        if (current) setPreview(value)
      })
      .catch((failure: unknown) => {
        if (current) setError(errorMessage(failure))
      })
    return () => {
      current = false
    }
  }, [draft.id, attempt])
  return (
    <Tile className="acquisition-draft" aria-label="Recording draft review">
      <div className="section-heading">
        <div>
          <h2>Review recording</h2>
          <p className="description">
            {draft.participant_key} · {new Date(draft.created_at).toLocaleString()}
          </p>
        </div>
        <Tag type="blue">Not saved yet</Tag>
      </div>
      <div className="acquisition-draft__facts">
        <span>{(draft.sample_count / draft.metadata.sample_rate_hz).toFixed(1)} seconds</span>
        <span>
          {draft.metadata.channel_map.length} channels · {draft.metadata.sample_rate_hz} Hz
        </span>
        <span>
          {draft.sample_count.toLocaleString()} samples · {draft.metadata.units}
        </span>
      </div>
      <TextInput
        id={`draft-name-${draft.id}`}
        labelText="Recording name"
        value={name}
        maxLength={160}
        disabled={disabled}
        onChange={(event) => setName(event.target.value)}
        helperText="A short name to find this session in Recordings."
      />
      {error ? (
        <>
          <InlineNotification
            kind="error"
            title="Preview unavailable"
            subtitle={error}
            hideCloseButton
          />
          <Button size="sm" kind="ghost" onClick={() => setAttempt((value) => value + 1)}>
            Retry preview
          </Button>
        </>
      ) : preview ? (
        <RecordingWaveform detail={preview} />
      ) : (
        <InlineLoading description="Loading recorded signal…" />
      )}
      <p className="description">
        Save keeps this recording in your local library. Discard removes the draft from this
        computer.
      </p>
      <div className="actions">
        <Button
          size="sm"
          disabled={disabled || !draft.sample_count || !name.trim()}
          onClick={() =>
            void onAction(async () => {
              const saved = await window.myocontrol.request<Recording>('save_recording_draft', {
                recording_id: draft.id,
                name: name.trim(),
              })
              onSaved(saved)
            })
          }
        >
          Save recording
        </Button>
        <Button
          size="sm"
          kind="danger--ghost"
          disabled={disabled}
          onClick={() => setConfirmDiscard(true)}
        >
          Discard
        </Button>
      </div>
      {confirmDiscard && (
        <div className="acquisition-discard" role="group" aria-label="Confirm discarding recording">
          <p>Discard this unsaved recording? This cannot be undone.</p>
          <Button
            size="sm"
            kind="danger"
            disabled={disabled}
            onClick={() =>
              void onAction(async () => {
                await window.myocontrol.request('discard_recording_draft', {
                  recording_id: draft.id,
                })
                onDiscarded()
              })
            }
          >
            Discard recording
          </Button>
          <Button
            size="sm"
            kind="ghost"
            disabled={disabled}
            onClick={() => setConfirmDiscard(false)}
          >
            Keep reviewing
          </Button>
        </div>
      )}
    </Tile>
  )
}

export default function AcquisitionWorkspace(props: AcquisitionWorkspaceProps) {
  const {
    mode,
    onModeChange,
    status,
    signal,
    prediction,
    participant,
    onParticipantChange,
    address,
    onAddressChange,
    channels,
    onChannelsChange,
    rate,
    onRateChange,
    duration,
    onDurationChange,
    busy,
    disabled = false,
    onAction,
    onChooseModel,
    onDraftSaved,
  } = props
  const [drafts, setDrafts] = useState<Recording[]>([])
  const [draftError, setDraftError] = useState('')
  const [selectedDraft, setSelectedDraft] = useState('')
  const [savedNotice, setSavedNotice] = useState('')
  const [configurationOpen, setConfigurationOpen] = useState(!address.trim() && !status?.model)
  const reviewRegion = useRef<HTMLDivElement>(null)
  const mounted = useRef(true)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  const active = working(status)
  useEffect(() => {
    if (active) setConfigurationOpen(false)
  }, [active])
  useEffect(() => {
    if (status?.model) setConfigurationOpen(false)
  }, [status?.model?.name])
  const liveStatus = status as LiveStatus | null
  const liveActive = active && status?.mode === 'live'
  const captureActive = active && status?.mode === 'capture'
  const locked = active || busy || disabled || !status
  const ready = !locked && !!address.trim() && !!participant.trim()
  const durationValid = Number.isInteger(duration) && duration >= 1 && duration <= 1800
  const refreshDrafts = useCallback(async () => {
    if (props.replay) return
    try {
      const next = await readLibraryPages<Recording>('list_recording_drafts')
      if (mounted.current) {
        setDrafts(next)
        setDraftError('')
      }
    } catch (failure) {
      if (mounted.current) setDraftError(errorMessage(failure))
    }
  }, [props.replay])
  useEffect(() => {
    void refreshDrafts()
    return window.myocontrol.subscribe((event) => {
      if (['recordings', 'drafts'].includes(event.event)) void refreshDrafts()
    })
  }, [refreshDrafts])
  useEffect(() => {
    void refreshDrafts()
  }, [refreshDrafts, status?.state, liveStatus?.recording_active])
  const pending = drafts.filter(
    (draft) =>
      draft.status !== 'recording' &&
      !(liveStatus?.recording_active && draft.id === liveStatus.recording_draft_id),
  )
  const draft = pending.find((item) => item.id === selectedDraft) ?? pending[0]
  const focusReview = useCallback(() => {
    reviewRegion.current?.focus({ preventScroll: true })
    reviewRegion.current?.scrollIntoView({ block: 'start' })
  }, [])
  useEffect(() => {
    if (mode !== 'record' || !draft || props.replay) return
    const frame = window.requestAnimationFrame(focusReview)
    return () => window.cancelAnimationFrame(frame)
  }, [draft?.id, mode, props.replay, focusReview])
  const modelCompatible =
    !!status?.model &&
    status.model.channels === channels &&
    status.model.sample_rate_hz === Number(rate)
  const needsRest = !!status?.model?.requires_rest && !status.model.rest_ready
  const modelOrigin =
    status?.model?.condition === 'target_only'
      ? 'Trained on your recordings'
      : status?.model?.condition === 'personalised'
        ? 'Personalised model'
        : status?.model?.condition === 'source_only'
          ? 'Ready-made model'
          : 'Selected model'
  const nextStep = !status
    ? 'Starting the local runtime…'
    : status.state === 'connecting'
      ? 'Connecting to the sensor. Please wait.'
      : status.state === 'stopping'
        ? 'Stopping. Please wait before changing the setup.'
        : status.state === 'failed' || status.state === 'error'
          ? `Session stopped: ${status.message}`
          : liveActive
            ? 'Recognition is running. Try each gesture and watch the hand and channels.'
            : captureActive
              ? 'Recording the four channels. Stop when you have enough signal.'
              : !address.trim() || !participant.trim()
                ? 'Next: select your sensor and enter a participant code.'
                : mode === 'record'
                  ? 'Next: record a short signal check, or switch to Live recognition.'
                  : !status.model
                    ? 'Next: choose a ready-made model, or train using your own recordings.'
                    : !modelCompatible
                      ? 'The selected model does not match the four-channel input.'
                      : needsRest
                        ? 'Next: relax your hand and record a separate 10-second rest reference below.'
                        : 'Ready to start. Your selected model will recognise five gestures.'
  const start = (method: 'start_capture' | 'start_live_recognition') =>
    onAction(async () => {
      setSavedNotice('')
      await window.myocontrol.request(method, {
        address: address.trim(),
        participant_key: participant.trim(),
        channels: Array.from({ length: channels }, (_, index) => index),
        sample_rate_hz: Number(rate),
        ...(method === 'start_capture'
          ? { duration_seconds: duration, purpose: 'research', gesture: null }
          : {}),
      })
      await refreshDrafts()
    })
  if (props.replay)
    return (
      <ReplayWorkspace
        status={status}
        signal={signal}
        prediction={prediction}
        busy={busy}
        onAction={onAction}
        onExit={props.onExitReplay}
        onChooseModel={onChooseModel}
      />
    )
  return (
    <section className="acquisition-workspace" aria-label="Signal acquisition">
      <div className="workflow-next" role="status">
        {nextStep}
      </div>
      {!active &&
        (!status?.model ? (
          <ModelPaths
            onReady={() => {
              onModeChange('recognition')
              onChooseModel()
            }}
            onLearn={(path) => props.onLearn?.(path)}
            disabled={locked}
          />
        ) : (
          <details className="workflow-alternatives">
            <summary>Try another approach: ready-made, my recordings, or personalisation</summary>
            <ModelPaths
              onReady={onChooseModel}
              onLearn={(path) => props.onLearn?.(path)}
              disabled={locked}
            />
          </details>
        ))}
      <ContentSwitcher
        size="lg"
        selectedIndex={mode === 'record' ? 0 : 1}
        onChange={({ index }) => onModeChange(index === 1 ? 'recognition' : 'record')}
        aria-label="Acquisition mode"
      >
        <Switch name="record" text="Record signals" disabled={active || busy} />
        <Switch name="recognition" text="Live recognition" disabled={active || busy} />
      </ContentSwitcher>
      <Tile className="acquisition-configuration">
        <details
          open={configurationOpen && !active}
          onToggle={(event) => {
            if (!active) setConfigurationOpen(event.currentTarget.open)
          }}
        >
          <summary
            className="acquisition-configuration__summary"
            aria-disabled={active || busy}
            onClick={(event) => {
              if (active || busy) event.preventDefault()
            }}
          >
            <strong>Device and participant</strong>
            <span title={`${participant} / ${address} / ${channels} channels / ${rate} Hz`}>
              {participant || 'Participant not set'} / {address || 'No sensor selected'} /{' '}
              {channels} channels / {rate} Hz
            </span>
          </summary>
          <div className="acquisition-configuration__body">
            <div className="acquisition-configuration__primary">
              <TextInput
                id="participant"
                labelText="Participant pseudonym"
                value={participant}
                onChange={(event) => onParticipantChange(event.target.value)}
                disabled={locked}
                maxLength={100}
                helperText="Use a research identifier without personal details."
              />
              <SensorPicker address={address} onChange={onAddressChange} disabled={locked} />
            </div>
            <Accordion>
              <AccordionItem title={`Signal settings · ${channels} channels · ${rate} Hz`}>
                <div className="acquisition-configuration__advanced">
                  <p>4 channels / A1-A4 / 1000 Hz</p>
                  {mode === 'record' && (
                    <NumberInput
                      id="duration"
                      label="Maximum duration (seconds)"
                      helperText="You can stop earlier; recording ends automatically at this limit."
                      invalid={!durationValid}
                      invalidText="Enter a whole number from 1 to 1800 seconds."
                      min={1}
                      max={1800}
                      value={duration}
                      disabled={locked}
                      onChange={(_, state) => onDurationChange(Number(state.value))}
                    />
                  )}
                </div>
              </AccordionItem>
            </Accordion>
          </div>
        </details>
      </Tile>
      {savedNotice && (
        <div className="acquisition-save-feedback">
          <InlineNotification
            kind="success"
            title="Recording saved"
            subtitle={savedNotice}
            onCloseButtonClick={() => setSavedNotice('')}
          />
          {props.onOpenRecordings && (
            <Button size="sm" kind="ghost" onClick={props.onOpenRecordings}>
              Open in Recordings
            </Button>
          )}
        </div>
      )}
      {draftError && (
        <InlineNotification
          kind="error"
          title="Drafts unavailable"
          subtitle={draftError}
          hideCloseButton
        />
      )}
      {mode === 'recognition' && draft && (
        <div className="acquisition-pending-notice">
          <p role="status">Unsaved recording ready to review.</p>
          <Button size="sm" kind="ghost" onClick={focusReview}>
            Review recording
          </Button>
        </div>
      )}
      <div className="acquisition-toolbar acquisition-toolbar--sticky">
        {mode === 'record' ? (
          <>
            <div>
              <h2>
                {captureActive
                  ? 'Recording signals'
                  : draft
                    ? 'Recording ready to review'
                    : 'Record a signal session'}
              </h2>
              <p className="description">
                {draft
                  ? 'Review the unsaved signal below before starting another recording.'
                  : 'Start recording, stop when finished, then review and save the signal.'}
              </p>
            </div>
            <div className="actions">
              {captureActive ? (
                <Button
                  size="sm"
                  kind="danger"
                  renderIcon={Stop}
                  disabled={busy || status?.state === 'stopping'}
                  onClick={() =>
                    void onAction(async () => {
                      await window.myocontrol.request('stop')
                      await refreshDrafts()
                    })
                  }
                >
                  Stop recording
                </Button>
              ) : (
                <Button
                  size="sm"
                  renderIcon={RecordingIcon}
                  disabled={!ready || !durationValid || pending.length > 0}
                  onClick={() => void start('start_capture')}
                >
                  Start recording
                </Button>
              )}
            </div>
          </>
        ) : (
          <>
            <div>
              <span className="model-path-card__eyebrow">
                {status?.model ? `USING: ${modelOrigin}` : 'NO MODEL SELECTED'}
              </span>
              <h2>{status?.model?.name ?? 'Choose a recognition model'}</h2>
              <p className="description">
                {status?.model
                  ? `${status.model.channels} channels · ${status.model.sample_rate_hz} Hz · ${status.model.classes.length} gestures`
                  : 'Ready-made models need no personal training. Your trained models are under Saved models.'}
              </p>
              <p className="acquisition-live-note">
                Until you stop.{' '}
                {liveStatus?.recording_active
                  ? 'Recording to a draft'
                  : 'Signals are not saved unless Record session is on'}
              </p>
            </div>
            <div className="actions acquisition-recognition-controls">
              <div className="acquisition-record-toggle">
                <Toggle
                  id="live-record-session"
                  size="sm"
                  labelText="Record session"
                  labelA="Off"
                  labelB="On"
                  toggled={liveStatus?.recording_active ?? false}
                  disabled={!liveActive || busy || status?.state !== 'running'}
                  onToggle={(record) =>
                    void onAction(async () => {
                      await window.myocontrol.request(
                        record ? 'start_live_recording' : 'stop_live_recording',
                      )
                      await refreshDrafts()
                    })
                  }
                />
              </div>
              {!liveActive && (
                <Button size="sm" kind="tertiary" disabled={locked} onClick={onChooseModel}>
                  Choose model
                </Button>
              )}
              {!liveActive && status?.model && (
                <Button
                  size="sm"
                  kind="ghost"
                  disabled={locked}
                  onClick={() => void onAction(() => window.myocontrol.request('clear_model'))}
                >
                  Clear model
                </Button>
              )}
              {liveActive ? (
                <Button
                  size="sm"
                  kind="danger"
                  renderIcon={Stop}
                  disabled={busy || status?.state === 'stopping'}
                  onClick={() =>
                    void onAction(async () => {
                      await window.myocontrol.request('stop')
                      await refreshDrafts()
                    })
                  }
                >
                  Stop recognition
                </Button>
              ) : (
                <Button
                  size="sm"
                  renderIcon={Play}
                  disabled={!ready || !modelCompatible || needsRest}
                  onClick={() => void start('start_live_recognition')}
                >
                  Start recognition
                </Button>
              )}
            </div>
          </>
        )}
      </div>
      {mode === 'recognition' && status?.model && !modelCompatible && (
        <InlineNotification
          kind="info"
          title="Match the model inputs"
          subtitle={`Choose ${status.model.channels} channels at ${status.model.sample_rate_hz} Hz in Signal settings before starting recognition.`}
          hideCloseButton
        />
      )}
      {mode === 'recognition' && status?.model?.requires_rest && (
        <details className="workflow-rest" open={needsRest}>
          <summary>
            {needsRest ? 'Set up the rest reference' : 'Rest reference ready'}{' '}
            <HelpTip label="Why record rest?">
              Relative RMS and Two-stage LDA need your resting muscle level. This is a separate
              10-second recording, not model training. Record it again after moving electrodes.
            </HelpTip>
          </summary>
          <RestReferenceControls
            participant={participant}
            address={address}
            status={status}
            disabled={locked}
          />
        </details>
      )}
      {(mode === 'recognition' || !draft) && (
        <div
          className={`acquisition-visuals ${mode === 'recognition' ? 'acquisition-visuals--recognition' : ''}`}
        >
          <Monitor status={status} signal={signal} channels={channels} />
          {mode === 'recognition' && <RecognitionPreview status={status} prediction={prediction} />}
        </div>
      )}
      {draft && (
        <div
          className="acquisition-pending"
          ref={reviewRegion}
          tabIndex={-1}
          role="region"
          aria-label="Unsaved recording review"
        >
          {pending.length > 1 && (
            <Select
              id="pending-draft"
              labelText="Unsaved recordings"
              value={draft.id}
              onChange={(event) => setSelectedDraft(event.target.value)}
              disabled={busy}
            >
              {pending.map((item) => (
                <SelectItem
                  key={item.id}
                  value={item.id}
                  text={`${item.participant_key} · ${new Date(item.created_at).toLocaleString()} · ${(item.sample_count / item.metadata.sample_rate_hz).toFixed(1)} seconds`}
                />
              ))}
            </Select>
          )}
          <DraftReview
            draft={draft}
            disabled={busy || disabled}
            onAction={onAction}
            onSaved={(recording) => {
              setSavedNotice('Available in Recordings on this computer.')
              void refreshDrafts()
              onDraftSaved?.(recording)
            }}
            onDiscarded={() => void refreshDrafts()}
          />
        </div>
      )}
    </section>
  )
}

import { useCallback, useEffect, useRef, useState } from 'react'
import { Button, InlineNotification, Select, SelectItem, TextInput } from '@carbon/react'
import type { Status } from '../types'

type Props = { participant: string; address: string; status: Status | null; disabled: boolean }
type RestRecording = {
  id: string
  participant_key: string
  sample_count: number
  status: string
  gesture: string | null
  created_at: string
  metadata: { source_kind: string; channel_map: number[] }
}

export default function RestReferenceControls({ participant, address, status, disabled }: Props) {
  const [setup, setSetup] = useState('')
  const [hand, setHand] = useState('right')
  const [recording, setRecording] = useState('')
  const [captureId, setCaptureId] = useState<string | null>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const [message, setMessage] = useState(
    'Record 10 seconds of relaxed rest, then confirm the recording below.',
  )
  const [records, setRecords] = useState<RestRecording[]>([])
  const reference = status?.rest_reference
  const matches =
    !!reference && reference.participant_key === participant && reference.device === address.trim()
  const restored = useRef<string | null>(null)
  const invalidating = useRef<string | null>(null)
  const locked = disabled || pending
  const capturing =
    !!captureId &&
    status?.recording_id === captureId &&
    ['connecting', 'running', 'stopping'].includes(status.state)

  const refresh = useCallback(async () => {
    const response = await window.myocontrol.request<{ items: RestRecording[] }>('recordings')
    const compatible = response.items.filter(
      (r) =>
        r.participant_key === participant &&
        r.sample_count === 10000 &&
        r.status === 'completed' &&
        r.gesture === null &&
        r.metadata.source_kind === 'device' &&
        JSON.stringify(r.metadata.channel_map) === '[0,1,2,3]',
    )
    setRecords(compatible)
    return compatible
  }, [participant])
  useEffect(() => {
    setRecording('')
    setRecords([])
    void refresh().catch(() => undefined)
  }, [refresh])
  // Mounting a screen must not revoke an explicitly bound reference.
  useEffect(() => {
    if (!reference || !matches || restored.current === reference.id) return
    restored.current = reference.id
    setSetup(reference.setup_id)
    setHand(reference.hand)
    setRecording(reference.recording_id)
  }, [reference, matches])
  useEffect(() => {
    if (!reference || matches || disabled || invalidating.current === reference.id) return
    invalidating.current = reference.id
    void window.myocontrol.request('clear_rest_reference').catch((failure) => {
      invalidating.current = null
      setError(String(failure))
    })
  }, [reference, matches, disabled])
  useEffect(() => {
    if (
      !captureId ||
      status?.recording_id !== captureId ||
      !['idle', 'failed'].includes(status.state)
    )
      return
    const finishedId = captureId
    setCaptureId(null)
    void refresh()
      .then((items) => {
        if (items.some((item) => item.id === finishedId)) {
          setRecording(finishedId)
          setMessage(
            '10 seconds recorded. Confirm that your hand was relaxed, then use this rest recording.',
          )
        } else {
          setError(
            'The rest recording did not complete 10 seconds. Record it again; no reference was activated.',
          )
        }
      })
      .catch((failure) => setError(String(failure)))
  }, [captureId, status?.recording_id, status?.state, refresh])

  async function action(operation: () => Promise<unknown>) {
    setPending(true)
    setError('')
    try {
      await operation()
    } catch (failure) {
      setError(
        (failure instanceof Error ? failure.message : String(failure)).replace(
          /^Error invoking remote method '[^']+': Error: /,
          '',
        ),
      )
    } finally {
      setPending(false)
    }
  }
  function invalidate(resetSelection = true) {
    if (resetSelection) setRecording('')
    if (reference) void action(() => window.myocontrol.request('clear_rest_reference'))
  }

  return (
    <section aria-label="Separate rest reference">
      <p role="status">
        {matches
          ? `Rest ready for ${participant} · ${reference.setup_id} · ${reference.windows} windows.`
          : capturing
            ? `Relax your hand: ${Math.min(10, Math.floor((status?.sample_count ?? 0) / 1000))} / 10 seconds recorded.`
            : message}
      </p>
      {error && (
        <InlineNotification
          kind="error"
          title="Rest reference needs attention"
          subtitle={error}
          onCloseButtonClick={() => setError('')}
        />
      )}
      <TextInput
        id="rest-setup"
        labelText="Electrode setup ID"
        value={setup}
        disabled={locked}
        helperText="Give this electrode placement a name, for example P2-session-1. Change it after moving electrodes."
        onChange={(event) => {
          setSetup(event.target.value)
          invalidate()
        }}
      />
      <Select
        id="rest-hand"
        labelText="Hand"
        value={hand}
        disabled={locked}
        onChange={(event) => {
          setHand(event.target.value)
          invalidate()
        }}
      >
        <SelectItem value="right" text="Right" />
        <SelectItem value="left" text="Left" />
      </Select>
      {!address.trim() && <p>Select the sensor above to record or confirm rest for this setup.</p>}
      {!setup.trim() && <p>Enter an electrode setup ID before recording.</p>}
      <div className="actions">
        <Button
          kind="tertiary"
          disabled={locked || !participant || !address.trim() || !setup.trim()}
          onClick={() =>
            void action(async () => {
              await window.myocontrol.request('clear_rest_reference')
              setRecording('')
              const capture = await window.myocontrol.request<Status>('start_capture', {
                address,
                participant_key: participant,
                sample_rate_hz: 1000,
                channels: [0, 1, 2, 3],
                duration_seconds: 10,
                purpose: 'research',
                gesture: null,
                draft: false,
              })
              setCaptureId(capture.recording_id)
              setMessage(
                'Relax the hand for 10 seconds. The finished recording will be selected automatically.',
              )
            })
          }
        >
          Record 10 s of rest
        </Button>
        {capturing && (
          <Button
            kind="danger--tertiary"
            disabled={pending || status?.state === 'stopping'}
            onClick={() => void action(() => window.myocontrol.request('stop'))}
          >
            Stop rest recording
          </Button>
        )}
        <Button kind="ghost" disabled={locked} onClick={() => void action(refresh)}>
          Refresh rest recordings
        </Button>
      </div>
      <Select
        id="rest-recording"
        labelText="Separate 10-second recording"
        value={recording}
        disabled={locked}
        helperText="Use only a separate recording made with this hand relaxed and the same electrode placement. Calibration/test rest trials cannot be used."
        onChange={(event) => {
          setRecording(event.target.value)
          invalidate(false)
        }}
      >
        <SelectItem value="" text="Choose a recording" />
        {records.map((r) => (
          <SelectItem
            key={r.id}
            value={r.id}
            text={`${new Date(r.created_at).toLocaleString()} · ${r.id.slice(0, 8)}`}
          />
        ))}
      </Select>
      <Button
        disabled={locked || !recording || !setup.trim() || !address.trim()}
        onClick={() =>
          void action(async () => {
            await window.myocontrol.request('use_rest_reference', {
              recording_id: recording,
              participant_key: participant,
              setup_id: setup,
              address,
              hand,
            })
            setMessage('Rest confirmed. You can continue with personalisation or recognition.')
          })
        }
      >
        Use this rest recording
      </Button>
    </section>
  )
}

import { useState } from 'react'
import { Button, Checkbox, InlineNotification, TextInput, Tile } from '@carbon/react'
import type { ResearchLibrary } from '../research'
import type { Recording, Status } from '../types'
import SensorPicker from './SensorPicker'
import GuidedCalibration from './GuidedCalibration'
import RestReferenceControls from './RestReferenceControls'

export default function NewSessionEvaluation({
  library,
  status,
  disabled,
  recordings,
  onAction,
  onSaved,
}: {
  library: ResearchLibrary
  status: Status | null
  disabled: boolean
  recordings: Recording[]
  onAction: (operation: () => Promise<unknown>) => Promise<void>
  onSaved: () => Promise<unknown>
}) {
  const [participant, setParticipant] = useState('P2')
  const [address, setAddress] = useState('')
  const [name, setName] = useState('MAL-Session2')
  const [selected, setSelected] = useState<string[]>([])
  const [dataset, setDataset] = useState('')
  const [collecting, setCollecting] = useState(false)
  const [saved, setSaved] = useState<Record<string, string>>({})
  const [error, setError] = useState('')
  const models = library.models.filter((m) => m.feature_contract.channels === 4)
  const chosen = models.filter((m) => selected.includes(m.id))
  const needsRest = chosen.some(
    (m) => !!m.artifact?.components || m.feature_contract.version === 'relative-log-rms-4ch-v1',
  )
  const rest = status?.rest_reference
  const restReady =
    !needsRest || (rest?.participant_key === participant.trim() && rest?.device === address.trim())
  const locked = disabled || collecting || !!dataset
  return (
    <div className="personalisation-workspace">
      <p>
        Evaluate saved models on the same new test recordings. Model weights remain unchanged.
        Results are saved in Experiments.
      </p>
      <Tile>
        <h3>1. Choose models and participant</h3>
        <TextInput
          id="new-test-name"
          labelText="Experiment name prefix"
          value={name}
          disabled={disabled || Object.keys(saved).length > 0}
          onChange={(e) => setName(e.target.value)}
        />
        <TextInput
          id="new-test-participant"
          labelText="Participant"
          value={participant}
          disabled={locked}
          onChange={(e) => setParticipant(e.target.value)}
          helperText="Use the same participant ID to check their models in a later session."
        />
        {models.map((m) => (
          <Checkbox
            key={m.id}
            id={`test-model-${m.id}`}
            labelText={`${m.name} · ${m.condition.replaceAll('_', ' ')}`}
            checked={selected.includes(m.id)}
            disabled={locked}
            onChange={(_, { checked }) =>
              setSelected((ids) => (checked ? [...ids, m.id] : ids.filter((id) => id !== m.id)))
            }
          />
        ))}
        {!models.length && <p>No saved four-channel models available.</p>}
      </Tile>
      {chosen.length > 0 && (
        <>
          <Tile>
            <h3>2. Connect and prepare</h3>
            <SensorPicker address={address} onChange={setAddress} disabled={locked} />
            <p>
              Four physical channels A1–A4, 1000 Hz. Keep electrode placement unchanged throughout
              this test session. Record whether electrodes were reapplied in the session note.
            </p>
            {needsRest && (
              <>
                <p>
                  The selected gated models need a separate 10-second rest recording from this
                  setup. Record and confirm it before collecting gestures.
                </p>
                <RestReferenceControls
                  participant={participant.trim()}
                  address={address}
                  status={status}
                  disabled={disabled || collecting || !!dataset}
                />
              </>
            )}
            {!collecting && !dataset && (
              <Button
                disabled={disabled || !participant.trim() || !address.trim() || !restReady}
                onClick={() => setCollecting(true)}
              >
                Continue to test recording
              </Button>
            )}
          </Tile>
          {collecting && !dataset && (
            <GuidedCalibration
              testOnly
              address={address}
              participant={participant.trim()}
              channels={4}
              rate={1000}
              disabled={disabled}
              onAction={onAction}
              recordings={recordings}
              onComplete={(id) => {
                if (id) {
                  setDataset(id)
                  setCollecting(false)
                }
              }}
            />
          )}
          {dataset && (
            <Tile>
              <h3>3. Evaluate on the saved test session</h3>
              <p>
                Ten test recordings. Every selected model uses the same recordings; no training is
                performed.
              </p>
              <Button
                disabled={
                  disabled || !name.trim() || !restReady || chosen.every((m) => saved[m.id])
                }
                onClick={() =>
                  void onAction(async () => {
                    setError('')
                    try {
                      for (const model of chosen) {
                        if (saved[model.id]) continue
                        const title = `${name.trim()} · ${model.name}`
                        await window.myocontrol.request('evaluate_research_model', {
                          dataset_id: dataset,
                          model_id: model.id,
                          name: title,
                        })
                        setSaved((current) => ({ ...current, [model.id]: title }))
                      }
                    } catch (failure) {
                      setError(failure instanceof Error ? failure.message : 'Evaluation failed')
                    } finally {
                      await onSaved()
                    }
                  })
                }
              >
                Evaluate selected models
              </Button>
              {Object.values(saved).map((title) => (
                <p key={title}>Saved in Experiments: {title}</p>
              ))}
            </Tile>
          )}
        </>
      )}
      {error && (
        <InlineNotification
          kind="error"
          title="Evaluation needs attention"
          subtitle={error}
          onCloseButtonClick={() => setError('')}
        />
      )}
    </div>
  )
}

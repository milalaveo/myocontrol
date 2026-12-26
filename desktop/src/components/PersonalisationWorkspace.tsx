import ModelPaths, { type LearningPath } from './ModelPaths'
import HelpTip from './HelpTip'
import RestReferenceControls from './RestReferenceControls'
import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Accordion,
  AccordionItem,
  Button,
  Form,
  InlineLoading,
  InlineNotification,
  Select,
  SelectItem,
  Tag,
  TextInput,
  Tile,
} from '@carbon/react'
import { Add, ArrowRight, Play } from '@carbon/icons-react'
import {
  emptyResearch,
  gestureName,
  isTargetDataset,
  percentage,
  unknownTraining,
  type ResearchLibrary,
  type ResearchModel,
  type ResearchResult,
} from '../research'
import { readLibraryPages } from '../library-pages'
import type { Recording, Status } from '../types'
import GuidedCalibration from './GuidedCalibration'
import SensorPicker from './SensorPicker'
import { compatibleModel } from './ResearchSetup'
import './personalisation-workspace.scss'

export type PersonalisationWorkspaceProps = {
  path?: LearningPath
  onPathChange?: (path: LearningPath) => void
  status: Status | null
  address: string
  participant: string
  channels: number
  rate: number
  disabled: boolean
  recordings: Recording[]
  onParticipantChange: (value: string) => void
  onAddressChange: (value: string) => void
  onChannelsChange: (value: number) => void
  onRateChange: (value: number) => void
  onAction: (operation: () => Promise<unknown>) => Promise<void>
  onChooseModel: () => void
  onReadyModel?: () => void
  onOpenExperiments: (datasetId?: string) => void
  onUseModel?: (model: NonNullable<Status['model']>) => void
  onInspect?: (recording: Recording) => void
}

const gestures = ['rest', 'fist', 'finger_spread', 'wrist_flexion', 'wrist_extension']
const message = (error: unknown) =>
  error instanceof Error
    ? error.message.replace(/^Error invoking remote method '[^']+': Error: /, '')
    : 'The operation could not be completed'

export default function PersonalisationWorkspace({
  status,
  path = 'personalised',
  onPathChange,
  address,
  participant,
  channels,
  rate,
  disabled,
  recordings,
  onParticipantChange,
  onAddressChange,
  onChannelsChange,
  onRateChange,
  onAction,
  onChooseModel,
  onReadyModel,
  onOpenExperiments,
  onUseModel,
  onInspect,
}: PersonalisationWorkspaceProps) {
  const targetOnly = path === 'target_only'
  const [library, setLibrary] = useState<ResearchLibrary>(emptyResearch)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [dataMode, setDataMode] = useState('device')
  const [datasetId, setDatasetId] = useState('')
  const [sourceId, setSourceId] = useState('')
  const [budget, setBudget] = useState('1')
  const [name, setName] = useState('')
  const [working, setWorking] = useState(false)
  const [output, setOutput] = useState<{ model: ResearchModel; result: ResearchResult } | null>(
    null,
  )
  const mounted = useRef(true)
  const refresh = useCallback(async () => {
    const [datasets, models] = await Promise.all([
      readLibraryPages<ResearchLibrary['datasets'][number]>('research_page', {
        collection: 'datasets',
      }),
      readLibraryPages<ResearchModel>('research_page', { collection: 'models' }),
    ])
    if (mounted.current) setLibrary({ ...emptyResearch, datasets, models })
  }, [])
  useEffect(() => {
    mounted.current = true
    void refresh()
      .catch((failure) => {
        if (mounted.current) setError(message(failure))
      })
      .finally(() => {
        if (mounted.current) setLoading(false)
      })
    const unsubscribe = window.myocontrol.subscribe((event) => {
      if (
        ['research', 'research-updated', 'recordings'].includes(event.event) ||
        (event.event === 'calibration' && (event.data as { status?: string }).status !== 'running')
      )
        void refresh().catch((failure) => {
          if (mounted.current) setError(message(failure))
        })
    })
    return () => {
      mounted.current = false
      unsubscribe()
    }
  }, [refresh])

  const localIds = new Set(recordings.map((row) => row.id))
  const datasets = library.datasets
    .filter(isTargetDataset)
    .filter((item) => item.recording_ids.every((id) => localIds.has(id)))
  const dataset = datasets.find((item) => item.id === datasetId)
  const sources = library.models.filter((model) => {
    if (
      model.condition !== 'source_only' ||
      model.source_model_eligible !== true ||
      unknownTraining(model)
    )
      return false
    if (dataMode === 'saved') return !!dataset && compatibleModel(model, dataset)
    const contract = model.feature_contract
    return (
      model.source_kind !== 'synthetic' &&
      (contract.units === 'ADC counts' ||
        ['window-normalized', 'relative-log-rms'].includes(String(contract.units))) &&
      contract.channels === channels &&
      contract.sample_rate_hz === rate &&
      JSON.stringify(contract.channel_map) ===
        JSON.stringify(Array.from({ length: channels }, (_, index) => index)) &&
      JSON.stringify(model.classes) === JSON.stringify(gestures)
    )
  })
  const source = sources.find((model) => model.id === sourceId)
  const available = dataset
    ? typeof dataset.calibration_repetitions === 'number'
      ? dataset.calibration_repetitions
      : Math.min(...Object.values(dataset.calibration_repetitions))
    : 0
  const budgets = [1, 2, 3].filter((count) => count <= available)
  const selectedBudget = budgets.includes(Number(budget)) ? Number(budget) : budgets[0]
  const busy = disabled || working
  const target = dataMode === 'saved' ? dataset?.participant_key : participant.trim()
  const needsRest =
    !targetOnly &&
    !!source &&
    (!!source.artifact?.components || source.feature_contract.version === 'relative-log-rms-4ch-v1')
  const restReady =
    !!status?.rest_reference &&
    status.rest_reference.participant_key === target &&
    status.rest_reference.device === address.trim()

  const useDataset = (id?: string) => {
    if (!id) return
    setDatasetId(id)
    setDataMode('saved')
    setOutput(null)
    void refresh().catch((failure) => setError(message(failure)))
  }

  return (
    <section className="personalisation-workspace" aria-label="Personalisation workspace">
      <header className="personalisation-heading">
        <div>
          <h2>{targetOnly ? 'Train on my recordings' : 'Personalise a ready-made model'}</h2>
          <p>
            One guided session. Separate calibration and test recordings. A saved model you can use
            live.
          </p>
        </div>
        <Button
          kind="ghost"
          size="sm"
          renderIcon={ArrowRight}
          disabled={busy}
          onClick={() => onOpenExperiments(dataset?.id)}
        >
          Use saved data in Experiments
        </Button>
      </header>

      <details className="workflow-alternatives">
        <summary>Change training approach</summary>
        <ModelPaths
          onReady={onReadyModel ?? onChooseModel}
          onLearn={(next) => {
            onPathChange?.(next)
            setOutput(null)
          }}
          selected={path}
          disabled={busy}
        />
      </details>
      <p className="workflow-next" role="status">
        {output
          ? 'Model saved. Use it live or inspect the test results.'
          : !dataset
            ? 'Next: record a guided session or choose saved recordings.'
            : targetOnly
              ? 'Next: train using your calibration only. Your test recordings stay separate.'
              : !source
                ? 'Next: choose the ready-made model to adapt.'
                : needsRest && !restReady
                  ? 'Next: record and confirm 10 seconds of separate rest below.'
                  : 'Next: run personalisation and review the test results.'}
      </p>
      {error && (
        <InlineNotification
          kind="error"
          title="Personalisation needs attention"
          subtitle={error}
          onCloseButtonClick={() => setError('')}
        />
      )}
      {loading && <InlineLoading description="Loading source models and saved datasets…" />}

      <Tile className="personalisation-step">
        <div className="personalisation-step__heading">
          <span className="personalisation-step__number">1</span>
          <h2>Choose the target data</h2>
        </div>
        <Select
          id="personalisation-data-mode"
          labelText="Calibration data"
          value={dataMode}
          disabled={busy}
          onChange={(event) => {
            setDataMode(event.target.value)
            setSourceId('')
            setOutput(null)
          }}
        >
          <SelectItem value="device" text="Record a new guided session with a sensor" />
          <SelectItem value="saved" text="Use an existing calibration and test dataset" />
        </Select>
        {dataMode === 'saved' && (
          <>
            <Select
              id="personalisation-dataset"
              labelText="Saved dataset"
              value={dataset?.id ?? ''}
              disabled={busy || loading}
              onChange={(event) => {
                setDatasetId(event.target.value)
                setSourceId('')
                setOutput(null)
              }}
            >
              <SelectItem value="" text="Choose a saved dataset" />
              {datasets.map((item) => (
                <SelectItem
                  key={item.id}
                  value={item.id}
                  text={`${item.name} · ${item.participant_key} · ${item.source_kind}`}
                />
              ))}
            </Select>
            {dataset ? (
              <p className="personalisation-target" role="status">
                Target participant: <strong>{dataset.participant_key}</strong>. {dataset.channels}{' '}
                channels at {dataset.sample_rate_hz} Hz.{' '}
                {dataset.source_kind === 'synthetic'
                  ? 'Synthetic demo data.'
                  : 'Saved recordings.'}{' '}
              </p>
            ) : (
              <p className="description">
                Choose a saved session, or record a new one. The same session can be used for
                target-only training and personalisation.
              </p>
            )}
            <Button
              kind="ghost"
              size="sm"
              disabled={busy}
              onClick={() => onOpenExperiments(dataset?.id)}
            >
              Browse or create a dataset
            </Button>
          </>
        )}
      </Tile>

      {dataMode === 'device' && (
        <Tile className="personalisation-context">
          <div className="personalisation-context__fields">
            <TextInput
              id="personalisation-participant"
              labelText="Participant for new recordings"
              placeholder="Participant code"
              value={participant}
              maxLength={100}
              disabled={busy}
              onChange={(event) => onParticipantChange(event.target.value)}
              helperText="Use a pseudonym, without personal details."
            />
            <SensorPicker address={address} onChange={onAddressChange} disabled={busy} />
          </div>
          <Accordion size="sm">
            <AccordionItem title={`Signal settings · ${channels} channels · ${rate} Hz`}>
              <div className="personalisation-signal-settings">
                <p>4 channels / A1-A4 / 1000 Hz</p>
              </div>
              <p className="description">
                Guided sessions use rest, fist, finger spread, wrist flexion and wrist extension
                with four physical channels at 1000 Hz. Other gesture protocols require a separately
                prepared dataset.
              </p>
            </AccordionItem>
          </Accordion>
        </Tile>
      )}
      <details className="workflow-alternatives">
        <summary>Review training setup</summary>
        <dl className="personalisation-summary" aria-label="Personalisation choices">
          <div>
            <dt>Target participant</dt>
            <dd>
              {target || (dataMode === 'saved' ? 'Choose a dataset' : 'Enter a participant code')}
            </dd>
          </div>
          <div>
            <dt>Source model</dt>
            <dd>
              {targetOnly
                ? 'Not used — your recordings only'
                : (source?.name ?? 'Choose a source model')}
            </dd>
          </div>
          <div>
            <dt>Output</dt>
            <dd>{output?.model.name ?? 'New saved model and separate test result'}</dd>
          </div>
        </dl>
      </details>

      {!targetOnly && (
        <>
          <Tile className="personalisation-step">
            <div className="personalisation-step__heading">
              <span className="personalisation-step__number">2</span>
              <h2>Choose a source model</h2>
            </div>
            <p className="description">
              Choose a model with known source training and adaptation material that matches the
              target signal contract.
            </p>
            <Select
              id="personalisation-source"
              labelText="Source model"
              value={source?.id ?? ''}
              disabled={busy || loading}
              onChange={(event) => {
                setSourceId(event.target.value)
                setOutput(null)
              }}
            >
              <SelectItem
                value=""
                text={
                  sources.length ? 'Choose a compatible source model' : 'No compatible source model'
                }
              />
              {sources.map((model) => (
                <SelectItem
                  key={model.id}
                  value={model.id}
                  text={`${model.name} · ${model.family.toUpperCase()} · ${model.source_kind}`}
                />
              ))}
            </Select>
            {source && (
              <p className="description">
                {source.classes.map(gestureName).join(' · ')}.{' '}
                {source.source_kind === 'synthetic'
                  ? 'Synthetic source for compatible demo data.'
                  : 'Compatible signal settings; performance on this participant is measured by the test.'}
              </p>
            )}
            {dataMode === 'device' && !sources.length && (
              <p className="description">
                Choose a ready-made DB2 model below to make it available for adaptation, or import a
                compatible source package.
              </p>
            )}
            <div className="personalisation-actions">
              <Button
                kind="tertiary"
                size="sm"
                renderIcon={Add}
                disabled={busy}
                onClick={() =>
                  void onAction(async () => {
                    setError('')
                    try {
                      const imported = await window.myocontrol.importResearchPackage()
                      await refresh()
                      if (
                        imported &&
                        typeof imported === 'object' &&
                        'id' in imported &&
                        typeof imported.id === 'string'
                      )
                        setSourceId(imported.id)
                      setOutput(null)
                    } catch (failure) {
                      setError(message(failure))
                    }
                  })
                }
              >
                Import source package
              </Button>
              <Button kind="ghost" size="sm" disabled={busy} onClick={onChooseModel}>
                Choose ready-made source
              </Button>
            </div>
            <p className="description">
              Source packages include the training history and the material needed for adaptation.
            </p>
          </Tile>
        </>
      )}

      {needsRest && target && (
        <Tile className="personalisation-step">
          <h2>Record separate rest before personalisation</h2>
          <p>
            This model needs 10 seconds with your hand relaxed. This is separate from the rest
            gesture in calibration and test recordings. Participant: <strong>{target}</strong>.
          </p>
          {dataMode === 'saved' && (
            <SensorPicker address={address} onChange={onAddressChange} disabled={busy} />
          )}
          <RestReferenceControls
            participant={target}
            address={address}
            status={status}
            disabled={busy}
          />
        </Tile>
      )}

      {dataMode === 'device' && (
        <GuidedCalibration
          address={address}
          participant={participant}
          channels={channels}
          rate={rate}
          disabled={busy}
          onAction={onAction}
          onComplete={useDataset}
          recordings={recordings}
          onInspect={onInspect}
        />
      )}

      <Tile className="personalisation-step">
        <div className="personalisation-step__heading">
          <span className="personalisation-step__number">{targetOnly ? '2' : '3'}</span>
          <h2>{targetOnly ? 'Train and evaluate' : 'Adapt and evaluate'}</h2>
          <HelpTip label="Why separate test recordings?">
            Calibration recordings teach the model. Test recordings are used only to measure it.
            Compare models on the same saved dataset and calibration budget.
          </HelpTip>
        </div>
        <p className="description">
          This step saves a new model automatically and measures it on the fixed test recordings. A
          higher score is not guaranteed. Target-only uses LDA; other algorithms are available in
          Experiments.
        </p>
        {dataMode !== 'saved' || !dataset ? (
          <p>Finish recording and choose its saved dataset, or select an existing dataset above.</p>
        ) : (
          <Form
            onSubmit={(event) => {
              event.preventDefault()
              if ((!targetOnly && !source) || !selectedBudget || (needsRest && !restReady)) return
              void onAction(async () => {
                setWorking(true)
                setError('')
                setOutput(null)
                try {
                  const completed = await window.myocontrol.request<{
                    model: ResearchModel
                    result: ResearchResult
                  }>('run_research', {
                    dataset_id: dataset.id,
                    ...(!targetOnly && source ? { source_model_id: source.id } : {}),
                    family: targetOnly ? 'lda' : source!.family,
                    condition: path,
                    budget: selectedBudget,
                    name:
                      name.trim() ||
                      `${target} · ${targetOnly ? 'My recordings' : 'Personalised'} · K=${selectedBudget}`,
                  })
                  setOutput(completed)
                  await refresh()
                } catch (failure) {
                  setError(message(failure))
                } finally {
                  setWorking(false)
                }
              })
            }}
          >
            <div className="personalisation-run-fields">
              <TextInput
                id="personalisation-name"
                labelText="Experiment name (optional)"
                value={name}
                maxLength={100}
                disabled={busy}
                onChange={(event) => setName(event.target.value)}
              />
              <Select
                id="personalisation-budget"
                labelText="Calibration repetitions per gesture"
                value={String(selectedBudget ?? '')}
                disabled={busy || !budgets.length}
                onChange={(event) => setBudget(event.target.value)}
              >
                {budgets.map((count) => (
                  <SelectItem key={count} value={String(count)} text={String(count)} />
                ))}
              </Select>
            </div>
            <p className="personalisation-target">
              Target: <strong>{target}</strong> · Source:{' '}
              <strong>
                {targetOnly
                  ? 'Your recordings only (LDA)'
                  : (source?.name ?? 'Choose a source model')}
              </strong>{' '}
              · {selectedBudget ?? 0} calibration repetitions per gesture. Test repetitions remain
              separate.
            </p>
            <Button
              type="submit"
              size="sm"
              renderIcon={Play}
              disabled={
                busy || (!targetOnly && !source) || !selectedBudget || (needsRest && !restReady)
              }
            >
              {working
                ? 'Training and checking…'
                : targetOnly
                  ? 'Train and save model'
                  : 'Run personalisation'}
            </Button>
          </Form>
        )}
        {needsRest && !restReady && (
          <p role="status">
            Record and confirm a separate 10-second rest reference above to enable personalisation.
          </p>
        )}
        {working && (
          <InlineLoading description="Adapting the model and evaluating the fixed test…" />
        )}
        {output && (
          <div className="personalisation-output" role="status">
            <Tag type="green">Saved locally</Tag>
            <p>
              Your model is available in Choose model → Saved models. Selecting it does not start
              the sensor.
            </p>
            <h3>{output.model.name}</h3>
            <p>
              {output.model.family.toUpperCase()} · {output.result.target_participant_key} ·
              Accuracy {percentage(output.result.metrics.accuracy)} · Macro F1{' '}
              {percentage(output.result.metrics.macro_f1)}
            </p>
            {output.result.source_kind === 'synthetic' && (
              <p>Synthetic engineering demo; these scores do not measure real EMG performance.</p>
            )}
            <div className="personalisation-actions">
              <Button
                kind="tertiary"
                size="sm"
                onClick={() => onOpenExperiments(output.result.dataset_id)}
              >
                View experiment and results
              </Button>
              {onUseModel && (
                <Button
                  kind="primary"
                  size="sm"
                  disabled={busy}
                  onClick={() =>
                    void onAction(async () => {
                      const selected = await window.myocontrol.request<
                        NonNullable<Status['model']>
                      >('use_research_model', { model_id: output.model.id })
                      onUseModel(selected)
                    })
                  }
                >
                  Use in live recognition
                </Button>
              )}
            </div>
          </div>
        )}
      </Tile>
    </section>
  )
}

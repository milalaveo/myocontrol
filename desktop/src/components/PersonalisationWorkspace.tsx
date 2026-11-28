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
  onOpenExperiments: (datasetId?: string) => void
  onUseModel?: (model: NonNullable<Status['model']>) => void
  onInspect?: (recording: Recording) => void
}

const gestures = ['rest', 'fist', 'finger_spread']
const message = (error: unknown) =>
  error instanceof Error ? error.message : 'The operation could not be completed'

export default function PersonalisationWorkspace({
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
  onOpenExperiments,
  onUseModel,
  onInspect,
}: PersonalisationWorkspaceProps) {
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
      contract.units === 'ADC counts' &&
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
          <h2>Adapt a model to a participant</h2>
          <p>Adapt a source model to a participant, then measure it on separate test recordings.</p>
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
                <Select
                  id="personalisation-channels"
                  labelText="BITalino channels"
                  value={String(channels)}
                  disabled={busy}
                  onChange={(event) => onChannelsChange(Number(event.target.value))}
                >
                  {[2, 4].map((count) => (
                    <SelectItem
                      key={count}
                      value={String(count)}
                      text={`${count} channels · A1–A${count}`}
                    />
                  ))}
                </Select>
                <Select
                  id="personalisation-rate"
                  labelText="Sample rate"
                  value={String(rate)}
                  disabled={busy}
                  onChange={(event) => onRateChange(Number(event.target.value))}
                >
                  {rate !== 1000 && (
                    <SelectItem
                      value={String(rate)}
                      text={`${rate} Hz · unsupported for this protocol`}
                    />
                  )}
                  <SelectItem value="1000" text="1000 Hz" />
                </Select>
              </div>
              <p className="description">
                Guided sessions use rest, fist and finger spread with two or four channels at 1000
                Hz. Other gesture protocols require a separately prepared dataset.
              </p>
            </AccordionItem>
          </Accordion>
        </Tile>
      )}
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
                Choose or build a labelled dataset in Experiments. Demo recordings work without a
                connected sensor.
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

      <dl className="personalisation-summary" aria-label="Personalisation choices">
        <div>
          <dt>Target participant</dt>
          <dd>
            {target || (dataMode === 'saved' ? 'Choose a dataset' : 'Enter a participant code')}
          </dd>
        </div>
        <div>
          <dt>Source model</dt>
          <dd>{source?.name ?? 'Choose a source model'}</dd>
        </div>
        <div>
          <dt>Output</dt>
          <dd>{output?.model.name ?? 'New personalised model and fixed-test result'}</dd>
        </div>
      </dl>

      <Tile className="personalisation-step">
        <div className="personalisation-step__heading">
          <span className="personalisation-step__number">2</span>
          <h2>Choose a source model</h2>
        </div>
        <p className="description">
          Choose a model with known source training and adaptation material that matches the target
          signal contract.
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
            Built-in synthetic models are for demo recordings. A live BITalino session needs a
            source package trained with matching ADC units, channels and features.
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
          <span className="personalisation-step__number">3</span>
          <h2>Adapt and evaluate</h2>
        </div>
        <p className="description">
          Recording data does not adapt a model. This step saves a new personalised model and
          evaluates it on the dataset’s fixed test repetitions.
        </p>
        {dataMode !== 'saved' || !dataset ? (
          <p>Finish recording and choose its saved dataset, or select an existing dataset above.</p>
        ) : (
          <Form
            onSubmit={(event) => {
              event.preventDefault()
              if (!source || !selectedBudget) return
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
                    source_model_id: source.id,
                    family: source.family,
                    condition: 'personalised',
                    budget: selectedBudget,
                    ...(name.trim() ? { name: name.trim() } : {}),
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
              <strong>{source?.name ?? 'Choose a source model'}</strong> · {selectedBudget ?? 0}{' '}
              calibration repetitions per gesture. Test repetitions remain separate.
            </p>
            <Button
              type="submit"
              size="sm"
              renderIcon={Play}
              disabled={busy || !source || !selectedBudget}
            >
              {working ? 'Running personalisation…' : 'Run personalisation'}
            </Button>
          </Form>
        )}
        {working && (
          <InlineLoading description="Adapting the model and evaluating the fixed test…" />
        )}
        {output && (
          <div className="personalisation-output" role="status">
            <Tag type="green">Saved locally</Tag>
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
                  kind="ghost"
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
                  Use personalised model
                </Button>
              )}
            </div>
          </div>
        )}
      </Tile>
    </section>
  )
}

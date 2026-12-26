import { useEffect, useState } from 'react'
import {
  Button,
  InlineLoading,
  InlineNotification,
  Modal,
  Select,
  SelectItem,
  Tab,
  TabList,
  TabPanel,
  TabPanels,
  Tabs,
  Tag,
} from '@carbon/react'
import { readLibraryPages } from '../library-pages'
import { gestureName, modelConditionName, type ResearchModel } from '../research'
import type { Status } from '../types'

type PretrainedModel = {
  id: string
  name: string
  family: string
  source_kind: string
  description: string
  channels: number
  channel_map: number[] | null
  sample_rate_hz: number
  classes: string[]
  units: string | null
  adaptation_supported: boolean
  scope: string
  requires_rest?: boolean
}

type Props = {
  disabled: boolean
  onClose(): void
  onAction(operation: () => Promise<unknown>): Promise<void>
  onUseModel(model: NonNullable<Status['model']>): void
}

export default function ModelPicker({ disabled, onClose, onAction, onUseModel }: Props) {
  const [pretrained, setPretrained] = useState<PretrainedModel[]>([])
  const [saved, setSaved] = useState<ResearchModel[]>([])
  const [tab, setTab] = useState(0)
  const [selected, setSelected] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [warnings, setWarnings] = useState<string[]>([])
  const ready = pretrained.find((model) => model.id === selected)
  const existing = saved.find((model) => model.id === selected)

  useEffect(() => {
    let current = true
    Promise.all([
      window.myocontrol.request<{ items: PretrainedModel[]; warnings?: string[] }>(
        'list_pretrained_models',
      ),
      readLibraryPages<ResearchModel>('research_page', { collection: 'models' }),
    ])
      .then(([catalog, library]) => {
        if (current) {
          setPretrained(catalog.items)
          setWarnings(catalog.warnings ?? [])
          setSaved(library.filter((m) => m.feature_contract.channels === 4))
        }
      })
      .catch((failure: unknown) => {
        if (current)
          setError(failure instanceof Error ? failure.message : 'Could not load available models')
      })
      .finally(() => {
        if (current) setLoading(false)
      })
    return () => {
      current = false
    }
  }, [])

  async function useSelected() {
    if (!selected || disabled) return
    await onAction(async () => {
      try {
        const model = await window.myocontrol.request<NonNullable<Status['model']>>(
          tab === 0 ? 'use_pretrained_model' : 'use_research_model',
          tab === 0 ? { catalog_id: selected } : { model_id: selected },
        )
        onUseModel(model)
        onClose()
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : 'Could not select this model')
      }
    })
  }

  async function importFile() {
    await onAction(async () => {
      try {
        const model = (await window.myocontrol.importModel()) as Status['model']
        if (model) {
          onUseModel(model)
          onClose()
        }
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : 'Could not import this model')
      }
    })
  }

  const details = tab === 0 ? ready : existing
  const channels = ready && tab === 0 ? ready.channels : existing?.feature_contract.channels
  const rate = ready && tab === 0 ? ready.sample_rate_hz : existing?.feature_contract.sample_rate_hz

  return (
    <Modal
      open
      modalHeading="Choose a model"
      modalLabel="LOCAL RECOGNITION"
      size="md"
      primaryButtonText="Use selected model"
      secondaryButtonText="Cancel"
      primaryButtonDisabled={disabled || loading || tab === 2 || !details}
      onRequestClose={() => {
        if (!disabled) onClose()
      }}
      onSecondarySubmit={() => {
        if (!disabled) onClose()
      }}
      onRequestSubmit={() => void useSelected()}
    >
      <p className="description">
        Choose a ready-made model, reuse one you saved, or import an external model file. Selecting
        a model does not train it or create signal recordings.
      </p>
      {warnings.map((warning) => (
        <p key={warning} role="alert">
          {warning}
        </p>
      ))}
      {ready?.requires_rest && <p>Record 10 s of separate rest before recognition.</p>}
      <Tabs
        selectedIndex={tab}
        onChange={({ selectedIndex }) => {
          setTab(selectedIndex)
          setSelected('')
          setError('')
        }}
      >
        <TabList aria-label="Model source">
          <Tab>Ready-made</Tab>
          <Tab>Saved models</Tab>
          <Tab>Import a file</Tab>
        </TabList>
        <TabPanels>
          <TabPanel>
            <p className="description">
              Start without personal training. These DB2 models are ready to try; accuracy on your
              hand still needs checking.
            </p>
            <Select
              id="pretrained-model-choice"
              labelText="Ready-made model"
              value={selected}
              disabled={loading || disabled}
              onChange={(event) => setSelected(event.target.value)}
            >
              <SelectItem value="" text="Choose a model" />
              {pretrained.map((model) => (
                <SelectItem
                  key={model.id}
                  value={model.id}
                  text={`${model.name} · ${model.channels} channels`}
                />
              ))}
            </Select>
            {!loading && !pretrained.length && (
              <p>
                No ready-made models are available in this build. Saved models and file import are
                available in the other tabs.
              </p>
            )}
          </TabPanel>
          <TabPanel>
            <Select
              helperText="Models trained on your recordings and personalised models can be selected here for live recognition."
              id="saved-model-choice"
              labelText="Saved model"
              value={selected}
              disabled={loading || disabled || !saved.length}
              onChange={(event) => setSelected(event.target.value)}
            >
              <SelectItem value="" text="Choose a saved model" />
              {saved.map((model) => (
                <SelectItem
                  key={model.id}
                  value={model.id}
                  text={`${model.name} · ${model.condition === 'target_only' ? 'My recordings' : model.condition === 'personalised' ? 'Personalised' : 'Source model'} · ${model.family.toUpperCase()}${model.created_at ? ` · ${new Date(model.created_at).toLocaleString()}` : ''}`}
                />
              ))}
            </Select>
            {!loading && !saved.length && (
              <p>
                No saved models yet. Choose a ready-made model or finish an experiment to create
                your own.
              </p>
            )}
          </TabPanel>
          <TabPanel>
            <h3>Import a MyoControl model JSON</h3>
            <p>
              Use a <strong>model.json</strong> file exported from Models or prepared by the
              training workstation. It contains trained LDA/SVM/MLP parameters and the signal
              settings they require.
            </p>
            <p>
              Signal recordings are imported under Recordings. For personalisation, import a source
              package under Experiments; it includes the model and its adaptation material.
            </p>
            <Button size="sm" kind="tertiary" disabled={disabled} onClick={() => void importFile()}>
              Choose model JSON…
            </Button>
          </TabPanel>
        </TabPanels>
      </Tabs>
      {loading && <InlineLoading description="Loading available models…" />}
      {details && tab !== 2 && (
        <div className="model-picker-details">
          <Tag type={details.source_kind === 'synthetic' ? 'purple' : 'blue'}>
            {details.source_kind === 'synthetic'
              ? 'Synthetic demo'
              : tab === 0
                ? 'Pretrained model'
                : 'Saved model'}
          </Tag>
          <h3>{details.name}</h3>
          <p>
            {details.family.toUpperCase()} · {channels ?? 'Unspecified'} channels ·{' '}
            {rate ?? 'Unspecified'} Hz
          </p>
          <p>Gestures: {details.classes.map(gestureName).join(', ')}</p>
          {ready && tab === 0 ? (
            <>
              <p>{ready.description}</p>
              <p>
                Personalisation: {ready.adaptation_supported ? 'Available' : 'Unavailable'}.{' '}
                {ready.requires_rest
                  ? 'Requires separate 10-second rest.'
                  : 'No rest reference required.'}
              </p>
              <p className="caption">
                Source channels:{' '}
                {ready.channel_map?.map((channel) => channel + 1).join(', ') ?? 'Unspecified'} ·
                Units: {ready.units ?? 'Unspecified'}
              </p>
              <p className="caption">{ready.scope}</p>
            </>
          ) : (
            existing && <p className="caption">{modelConditionName(existing)}</p>
          )}
        </div>
      )}
      {error && (
        <InlineNotification
          kind="error"
          title="Model unavailable"
          subtitle={error}
          hideCloseButton
        />
      )}
    </Modal>
  )
}

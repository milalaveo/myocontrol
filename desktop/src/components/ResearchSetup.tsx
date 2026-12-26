import { useState } from 'react'
import {
  Button,
  Checkbox,
  Form,
  InlineLoading,
  Select,
  SelectItem,
  TextInput,
  Tile,
} from '@carbon/react'
import { Play } from '@carbon/icons-react'
import { unknownTraining } from '../research'
import type {
  Dataset,
  ResearchCondition,
  ResearchFamily,
  ResearchLibrary,
  ResearchModel,
} from '../research'

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(',')}]`
  if (value && typeof value === 'object')
    return JSON.stringify(
      Object.fromEntries(
        Object.entries(value)
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([key, item]) => [key, JSON.parse(canonical(item))]),
      ),
    )
  return JSON.stringify(value)
}

export function compatibleModel(model: ResearchModel, dataset: Dataset) {
  const contract = model.feature_contract
  return (
    contract.channels === dataset.channels &&
    contract.sample_rate_hz === dataset.sample_rate_hz &&
    canonical(model.classes) === canonical(dataset.classes) &&
    (!dataset.feature_contract ||
      canonical(contract) === canonical(dataset.feature_contract) ||
      (['time-domain-4ch-dc-common-rms-v1', 'relative-log-rms-4ch-v1'].includes(
        String(contract.version),
      ) &&
        canonical(contract.channel_map) === canonical(dataset.feature_contract.channel_map)))
  )
}

export default function ResearchSetup({
  library,
  initialDatasetId,
  disabled,
  onAction,
  onComplete,
}: {
  library: Omit<ResearchLibrary, 'datasets'> & { datasets: Dataset[] }
  initialDatasetId: string
  disabled: boolean
  onAction: (operation: () => Promise<unknown>) => Promise<void>
  onComplete: (id: string) => Promise<void>
}) {
  const [datasetId, setDatasetId] = useState(initialDatasetId)
  const [family, setFamily] = useState<ResearchFamily>('lda')
  const [condition, setCondition] = useState<ResearchCondition>('target_only')
  const [mode, setMode] = useState(
    library.datasets.find((d) => d.id === initialDatasetId)?.test_only ? 'evaluate' : 'train',
  )
  const [sourceIds, setSourceIds] = useState<Partial<Record<ResearchFamily, string>>>({})
  const [modelId, setModelId] = useState('')
  const [budget, setBudget] = useState('1')
  const [name, setName] = useState('')
  const [batch, setBatch] = useState(false)
  const [families, setFamilies] = useState<ResearchFamily[]>(['lda'])
  const [conditions, setConditions] = useState<ResearchCondition[]>(['target_only'])
  const [budgets, setBudgets] = useState([1, 2, 3])
  const [progress, setProgress] = useState('')
  const dataset = library.datasets.find((item) => item.id === datasetId) ?? library.datasets[0]
  if (!dataset) return null
  const compatible = library.models.filter((model) => compatibleModel(model, dataset))
  const sources = compatible.filter(
    (model) =>
      !unknownTraining(model) &&
      model.condition === 'source_only' &&
      model.source_model_eligible === true,
  )
  const source =
    sources.find((model) => model.id === sourceIds[family] && model.family === family) ??
    sources.find((model) => model.family === family)
  const evaluation = compatible.find((model) => model.id === modelId) ?? compatible[0]
  const available =
    typeof dataset.calibration_repetitions === 'number'
      ? dataset.calibration_repetitions
      : Math.min(...Object.values(dataset.calibration_repetitions))
  const plans = batch
    ? families.flatMap((chosenFamily) =>
        conditions.flatMap((chosenCondition) => {
          const selectedSource =
            sources.find(
              (model) => model.id === sourceIds[chosenFamily] && model.family === chosenFamily,
            ) ?? sources.find((model) => model.family === chosenFamily)
          if (chosenCondition !== 'target_only' && !selectedSource) return []
          return (
            chosenCondition === 'source_only' ? [1] : budgets.filter((count) => count <= available)
          ).map((count) => ({
            family: chosenFamily,
            condition: chosenCondition,
            budget: count,
            ...(selectedSource && chosenCondition !== 'target_only'
              ? { source_model_id: selectedSource.id }
              : {}),
          }))
        }),
      )
    : [
        {
          family,
          condition,
          budget: condition === 'source_only' ? 1 : Number(budget),
          ...(source && condition !== 'target_only' ? { source_model_id: source.id } : {}),
        },
      ]
  const toggle = <T,>(values: T[], item: T, checked: boolean) =>
    checked ? [...values, item] : values.filter((value) => value !== item)
  return (
    <Tile className="research-setup">
      <h2>New experiment</h2>
      <Form
        onSubmit={(event) => {
          event.preventDefault()
          void onAction(async () => {
            try {
              if (mode === 'evaluate') {
                if (!evaluation) throw new Error('Choose a compatible saved model')
                const completed = await window.myocontrol.request<{ run: { id: string } }>(
                  'evaluate_research_model',
                  {
                    dataset_id: dataset.id,
                    model_id: evaluation.id,
                    ...(name.trim() ? { name: name.trim() } : {}),
                  },
                )
                await onComplete(completed.run.id)
                return
              }
              let lastId = ''
              for (const [index, plan] of plans.entries()) {
                setProgress(
                  `Running ${index + 1} of ${plans.length}: ${plan.family.toUpperCase()} · ${plan.condition.replaceAll('_', ' ')} · calibration budget ${plan.condition === 'source_only' ? 0 : plan.budget}`,
                )
                const completed = await window.myocontrol.request<{ run: { id: string } }>(
                  'run_research',
                  {
                    dataset_id: dataset.id,
                    ...plan,
                    ...(name.trim()
                      ? {
                          name: batch
                            ? `${name.trim()} · ${plan.family} · ${plan.condition} · ${plan.condition === 'source_only' ? 0 : plan.budget}`
                            : name.trim(),
                        }
                      : {}),
                  },
                )
                lastId = completed.run.id
              }
              if (lastId) await onComplete(lastId)
            } finally {
              setProgress('')
            }
          })
        }}
      >
        <TextInput
          id="experiment-name"
          labelText="Experiment name (optional)"
          value={name}
          onChange={(event) => setName(event.target.value)}
          maxLength={100}
          disabled={disabled}
        />
        <Select
          id="experiment-dataset"
          labelText="Saved dataset"
          value={dataset.id}
          onChange={(event) => {
            setDatasetId(event.target.value)
            if (library.datasets.find((d) => d.id === event.target.value)?.test_only)
              setMode('evaluate')
            setCondition('target_only')
            setBudget('1')
            setSourceIds({})
            setModelId('')
          }}
          disabled={disabled}
        >
          {library.datasets.map((item) => (
            <SelectItem
              key={item.id}
              value={item.id}
              text={`${item.name} · ${item.participant_key}`}
            />
          ))}
        </Select>
        <Select
          id="experiment-mode"
          labelText="Operation"
          value={mode}
          onChange={(event) => setMode(event.target.value)}
          disabled={disabled}
        >
          <SelectItem value="train" text="Train or adapt a model" disabled={dataset.test_only} />
          <SelectItem value="evaluate" text="Evaluate a saved model on the frozen test" />
        </Select>
        {mode === 'evaluate' ? (
          <>
            <Select
              id="evaluation-model"
              labelText="Saved model"
              value={evaluation?.id ?? ''}
              disabled={disabled || !evaluation}
              onChange={(event) => setModelId(event.target.value)}
            >
              {!evaluation && (
                <SelectItem value="" text="No compatible model — import a model package first" />
              )}
              {compatible.map((model) => (
                <SelectItem
                  key={model.id}
                  value={model.id}
                  text={`${model.name} · ${model.family.toUpperCase()}`}
                />
              ))}
            </Select>
            {evaluation && unknownTraining(evaluation) && (
              <p className="description">
                Imported model: training provenance is unknown. This evaluates its predictions on
                the frozen test; it does not establish an independent training history.
              </p>
            )}
          </>
        ) : (
          <>
            <div className="form-row">
              <Select
                id="experiment-family"
                labelText="Model family"
                value={family}
                onChange={(event) => {
                  setFamily(event.target.value as ResearchFamily)
                  setCondition('target_only')
                }}
                disabled={disabled || batch}
              >
                {(['lda', 'svm', 'mlp'] as const).map((item) => (
                  <SelectItem key={item} value={item} text={item.toUpperCase()} />
                ))}
              </Select>
              <Select
                id="experiment-task"
                labelText="Task"
                value={condition}
                onChange={(event) => setCondition(event.target.value as ResearchCondition)}
                disabled={disabled || batch}
              >
                <SelectItem
                  value="target_only"
                  text={`Train target-only ${family.toUpperCase()}`}
                />
                <SelectItem
                  value="personalised"
                  text={`Personalise source ${family.toUpperCase()}`}
                  disabled={!source}
                />
                <SelectItem
                  value="source_only"
                  text={`Evaluate source ${family.toUpperCase()}`}
                  disabled={!source}
                />
              </Select>
            </div>
            <Select
              id="experiment-source-model"
              labelText="Source model package"
              value={source?.id ?? ''}
              disabled={disabled || batch || !source}
              onChange={(event) =>
                setSourceIds((current) => ({ ...current, [family]: event.target.value }))
              }
              helperText="Only compatible source packages with the statistics or replay data required for adaptation are available."
            >
              {!source && (
                <SelectItem value="" text="No compatible source package for this family" />
              )}
              {sources
                .filter((model) => model.family === family)
                .map((model) => (
                  <SelectItem
                    key={model.id}
                    value={model.id}
                    text={`${model.name} · ${model.family.toUpperCase()}`}
                  />
                ))}
            </Select>
            <Select
              id="experiment-budget"
              labelText="Calibration repetitions per gesture"
              value={budget}
              onChange={(event) => setBudget(event.target.value)}
              disabled={disabled || batch || condition === 'source_only'}
              helperText="Test recordings remain separate and unchanged across budgets."
            >
              {[1, 2, 3].map((count) => (
                <SelectItem
                  key={count}
                  value={String(count)}
                  text={`${count} ${count === 1 ? 'repetition' : 'repetitions'}`}
                  disabled={count > available}
                />
              ))}
            </Select>
            <Checkbox
              id="research-batch"
              labelText="Run a comparison batch"
              checked={batch}
              disabled={disabled}
              onChange={(_, { checked }) => setBatch(checked)}
            />
            {batch && (
              <fieldset className="research-batch">
                <legend>Batch selection</legend>
                {(['lda', 'svm', 'mlp'] as const).map((item) => (
                  <Checkbox
                    key={item}
                    id={`batch-${item}`}
                    labelText={item.toUpperCase()}
                    checked={families.includes(item)}
                    disabled={disabled}
                    onChange={(_, { checked }) => setFamilies(toggle(families, item, checked))}
                  />
                ))}
                {(['target_only', 'source_only', 'personalised'] as const).map((item) => (
                  <Checkbox
                    key={item}
                    id={`batch-${item}`}
                    labelText={item.replaceAll('_', ' ')}
                    checked={conditions.includes(item)}
                    disabled={disabled}
                    onChange={(_, { checked }) => setConditions(toggle(conditions, item, checked))}
                  />
                ))}
                {[1, 2, 3].map((item) => (
                  <Checkbox
                    key={item}
                    id={`batch-budget-${item}`}
                    labelText={`Budget ${item}`}
                    checked={budgets.includes(item)}
                    disabled={disabled || item > available}
                    onChange={(_, { checked }) => setBudgets(toggle(budgets, item, checked))}
                  />
                ))}
                {families.map((chosenFamily) => {
                  const candidates = sources.filter((model) => model.family === chosenFamily)
                  const selected =
                    candidates.find((model) => model.id === sourceIds[chosenFamily]) ??
                    candidates[0]
                  return (
                    <Select
                      key={chosenFamily}
                      id={`batch-source-${chosenFamily}`}
                      labelText={`${chosenFamily.toUpperCase()} source package`}
                      value={selected?.id ?? ''}
                      disabled={disabled || !selected}
                      onChange={(event) =>
                        setSourceIds((current) => ({
                          ...current,
                          [chosenFamily]: event.target.value,
                        }))
                      }
                    >
                      {!selected && <SelectItem value="" text="No compatible source package" />}
                      {candidates.map((model) => (
                        <SelectItem key={model.id} value={model.id} text={model.name} />
                      ))}
                    </Select>
                  )
                })}
                <p>
                  {plans.length} runs, sequentially. Tasks without a compatible source package are
                  omitted. A failure stops the batch; completed runs stay saved.
                </p>
              </fieldset>
            )}
          </>
        )}
        <div className="research-review" aria-label="Experiment data review">
          <p>
            {dataset.participant_key} · {dataset.channels} channels · {dataset.sample_rate_hz} Hz ·{' '}
            {dataset.source_kind}
          </p>
          <p>Frozen held-out test: {dataset.classes.join(', ')}. Runs on this computer.</p>
          <p>
            {dataset.validation_scope === 'independent_session'
              ? 'Calibration and test use separate capture sessions.'
              : 'Held-out repetitions: independent capture sessions are not established.'}
          </p>
        </div>
        {progress && <InlineLoading description={progress} />}
        <Button
          type="submit"
          size="sm"
          renderIcon={Play}
          disabled={
            disabled ||
            (mode === 'evaluate'
              ? !evaluation
              : !plans.length || (!batch && condition !== 'target_only' && !source))
          }
        >
          {mode === 'evaluate' ? 'Evaluate model' : batch ? 'Run batch' : 'Run experiment'}
        </Button>
      </Form>
    </Tile>
  )
}

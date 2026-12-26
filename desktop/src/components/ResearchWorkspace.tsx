import { useCallback, useEffect, useRef, useState } from 'react'
import {
  Button,
  CodeSnippet,
  InlineLoading,
  InlineNotification,
  Pagination,
  Modal,
  TextInput,
  Tag,
  Tile,
} from '@carbon/react'
import { Add, Renew } from '@carbon/icons-react'
import {
  conditionName,
  emptyResearch,
  gestureName,
  percentage,
  modelConditionName,
  isEvaluationDataset,
  type ResearchLibrary,
  type ResearchPage,
} from '../research'
import ResearchMetrics from './ResearchMetrics'
import DatasetBuilder from './DatasetBuilder'
import ResearchSetup from './ResearchSetup'
import NewSessionEvaluation from './NewSessionEvaluation'
import { readLibraryPages } from '../library-pages'
import type { Recording, Status, SyncStatus } from '../types'

type Props = {
  status?: Status | null
  page: ResearchPage
  inspectionOpen?: boolean
  initialDatasetId?: string
  disabled: boolean
  sync: SyncStatus
  recordings: Recording[]
  onAction: (operation: () => Promise<unknown>) => Promise<void>
  onUseModel: (model: NonNullable<Status['model']>) => void
  onChooseModel: () => void
  onInspect: (recording: Recording) => void
}

const failureMessage = (failure: unknown) =>
  failure instanceof Error ? failure.message : 'Could not load saved research'

export default function ResearchWorkspace({
  page,
  status = null,
  initialDatasetId = '',
  inspectionOpen = false,
  disabled,
  sync,
  recordings,
  onAction,
  onUseModel,
  onChooseModel,
  onInspect,
}: Props) {
  const [library, setLibrary] = useState<ResearchLibrary>(emptyResearch)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [newSession, setNewSession] = useState(false)
  const [creating, setCreating] = useState(!!initialDatasetId)
  const [preparingDemo, setPreparingDemo] = useState(false)
  const [buildingDataset, setBuildingDataset] = useState(false)
  const [datasetId, setDatasetId] = useState(initialDatasetId)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [detail, setDetail] = useState<Record<string, unknown> | null>(null)
  const detailTrigger = useRef<HTMLButtonElement | null>(null)
  const closeDetails = () => {
    setSelectedId(null)
    window.requestAnimationFrame(() => detailTrigger.current?.focus({ preventScroll: true }))
  }
  useEffect(() => {
    if (!selectedId || inspectionOpen) return
    const onEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      event.stopPropagation()
      closeDetails()
    }
    document.addEventListener('keydown', onEscape, true)
    return () => document.removeEventListener('keydown', onEscape, true)
  }, [selectedId, inspectionOpen])
  const [detailError, setDetailError] = useState('')
  const [detailLoading, setDetailLoading] = useState(false)
  const [search, setSearch] = useState('')
  const [listPage, setListPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const collection = page === 'Experiments' ? 'runs' : page === 'Models' ? 'models' : 'results'
  const localRecordingIds = new Set(recordings.map((recording) => recording.id))
  const operationalDatasets = library.datasets
    .filter(isEvaluationDataset)
    .filter((item) => item.recording_ids.every((id) => localRecordingIds.has(id)))
  const dataset =
    operationalDatasets.find((item) => item.id === datasetId) ?? operationalDatasets[0]
  const refresh = useCallback(async () => {
    setError('')
    const next = await window.myocontrol.request<ResearchLibrary>('research_library')
    const [datasets, runs, models, results] = await Promise.all([
      readLibraryPages<ResearchLibrary['datasets'][number]>('research_page', {
        collection: 'datasets',
      }),
      readLibraryPages<ResearchLibrary['runs'][number]>('research_page', { collection: 'runs' }),
      readLibraryPages<ResearchLibrary['models'][number]>('research_page', {
        collection: 'models',
      }),
      readLibraryPages<ResearchLibrary['results'][number]>('research_page', {
        collection: 'results',
      }),
    ])
    const complete = { ...next, datasets, runs, models, results }
    setLibrary(complete)
    return complete
  }, [])

  useEffect(() => {
    let current = true
    void refresh()
      .catch((failure) => {
        if (current) setError(failureMessage(failure))
      })
      .finally(() => {
        if (current) setLoading(false)
      })
    const unsubscribe = window.myocontrol.subscribe((event) => {
      if (['research', 'research-updated'].includes(event.event))
        void refresh().catch((failure) => {
          if (current) setError(failureMessage(failure))
        })
    })
    return () => {
      current = false
      unsubscribe()
    }
  }, [refresh])

  useEffect(() => {
    setSelectedId(null)
    setDetail(null)
    setSearch('')
    setListPage(1)
  }, [page])
  useEffect(() => {
    if (!selectedId) return
    let current = true
    setDetailLoading(true)
    setDetailError('')
    setDetail(null)
    void window.myocontrol
      .request<Record<string, unknown>>('research_detail', { collection, id: selectedId })
      .then((next) => {
        if (current) setDetail(next)
      })
      .catch((failure) => {
        if (current) setDetailError(failureMessage(failure))
      })
      .finally(() => {
        if (current) setDetailLoading(false)
      })
    return () => {
      current = false
    }
  }, [collection, selectedId])

  const models = new Map(library.models.map((model) => [model.id, model]))
  const datasets = new Map(library.datasets.map((item) => [item.id, item]))
  const selectedRun = library.runs.find((run) => run.id === selectedId)
  const selectedModel = library.models.find((model) => model.id === selectedId)
  const selectedResult = library.results.find((result) => result.id === selectedId)
  const selectedMetrics =
    page === 'Results'
      ? selectedResult?.metrics
      : page === 'Experiments'
        ? library.results.find(
            (result) => result.run_id === selectedId || result.id === selectedRun?.result_id,
          )?.metrics
        : undefined
  const publication = (runId: string | null | undefined) =>
    sync.research_entries?.find((entry) => entry.run_id === runId)
  const publicationName = (runId: string | null | undefined) => {
    const state = publication(runId)?.state
    if (state === 'synced') return 'Synced'
    if (state === 'sending') return 'Syncing'
    if (state === 'pending') return 'Waiting to sync'
    return state ? 'Needs attention' : 'Saved locally'
  }
  const selectedEvaluation =
    selectedResult ??
    library.results.find((result) =>
      selectedRun
        ? result.id === selectedRun.result_id
        : selectedModel
          ? result.model_id === selectedModel.id
          : false,
    )
  const historyOnly = selectedRun && ['failed', 'interrupted'].includes(selectedRun.status)
  const publicationRunId = selectedEvaluation?.run_id ?? selectedRun?.id
  const selectedPublication = publication(publicationRunId)
  const selectedDataset = datasets.get(
    selectedRun?.dataset_id ?? selectedModel?.dataset_id ?? selectedResult?.dataset_id ?? '',
  )
  const matching = <T,>(rows: T[]) =>
    rows.filter((row) => JSON.stringify(row).toLowerCase().includes(search.trim().toLowerCase()))
  const paged = <T,>(rows: T[]) =>
    matching(rows).slice((listPage - 1) * pageSize, listPage * pageSize)

  return (
    <section className="research-workspace" aria-label={`Local ${page.toLowerCase()}`}>
      <p className="description">
        {page === 'Experiments'
          ? 'Train, personalise and evaluate using saved recordings. A sensor is only needed to collect new signals.'
          : page === 'Models'
            ? 'Saved model versions and their input requirements. Select a compatible model for local recognition.'
            : 'Evaluations linked to their model, participant and frozen test data. Metrics are computed locally, then preserved with the report.'}
      </p>
      <div className="actions">
        {page === 'Models' && (
          <Button size="sm" kind="primary" disabled={disabled} onClick={onChooseModel}>
            Choose a model
          </Button>
        )}
        <Button
          size="sm"
          kind="tertiary"
          disabled={disabled}
          onClick={() =>
            void onAction(async () => {
              await window.myocontrol.importResearchPackage()
              await refresh()
            })
          }
        >
          Import model package
        </Button>
        {page === 'Experiments' && (
          <>
            <Button disabled={disabled || loading} onClick={() => setNewSession(true)}>
              Test models in a new session
            </Button>
            <Button
              size="sm"
              renderIcon={Add}
              disabled={disabled || loading || !operationalDatasets.length}
              onClick={() => setCreating((value) => !value)}
            >
              New experiment
            </Button>

            <Button
              size="sm"
              kind="ghost"
              disabled={disabled || loading}
              onClick={() => setBuildingDataset((value) => !value)}
            >
              Choose saved recordings
            </Button>
          </>
        )}
        <Button
          size="sm"
          kind="ghost"
          renderIcon={Renew}
          disabled={disabled || loading}
          onClick={() => {
            setLoading(true)
            void refresh()
              .catch((failure) => setError(failureMessage(failure)))
              .finally(() => setLoading(false))
          }}
        >
          Refresh research
        </Button>
      </div>
      {loading && <InlineLoading description="Loading saved research…" />}
      {preparingDemo && <InlineLoading description="Preparing labelled demo recordings…" />}
      {page === 'Experiments' && buildingDataset && (
        <DatasetBuilder
          recordings={recordings}
          disabled={disabled}
          onClose={() => setBuildingDataset(false)}
          onCreate={(body) =>
            onAction(async () => {
              const created = await window.myocontrol.request<import('../research').Dataset>(
                'create_research_dataset',
                body,
              )
              await refresh()
              setDatasetId(created.id)
              setBuildingDataset(false)
              setCreating(true)
            })
          }
        />
      )}
      {error && (
        <InlineNotification
          kind="error"
          title="Research unavailable"
          subtitle={error}
          onCloseButtonClick={() => setError('')}
        />
      )}
      {page === 'Experiments' && creating && dataset && (
        <ResearchSetup
          library={{ ...library, datasets: operationalDatasets }}
          initialDatasetId={dataset.id}
          disabled={disabled}
          onAction={onAction}
          onComplete={async (id) => {
            await refresh()
            setSelectedId(id)
            setCreating(false)
          }}
        />
      )}
      {newSession && (
        <Modal
          open
          passiveModal
          size="lg"
          modalHeading="Test models in a new session"
          preventCloseOnClickOutside
          onRequestClose={() => {
            if (!disabled) setNewSession(false)
          }}
        >
          <NewSessionEvaluation
            library={library}
            status={status}
            disabled={disabled}
            recordings={recordings}
            onAction={onAction}
            onSaved={refresh}
          />
        </Modal>
      )}
      {!loading && !error && library[collection].length === 0 && (
        <Tile className="research-empty">
          <h2>No {page.toLowerCase()} yet</h2>
          <p>
            {page === 'Experiments'
              ? 'Prepare the labelled demo dataset to complete a real offline experiment without a sensor.'
              : page === 'Models'
                ? 'Choose a ready-made model or finish an experiment. Selected and trained models will appear here.'
                : 'Finish an experiment with held-out evaluation to inspect its metrics here.'}
          </p>
        </Tile>
      )}
      {library[collection].length > 0 && (
        <div className="table-wrap">
          <TextInput
            id="research-search"
            labelText={`Search all ${page.toLowerCase()}`}
            value={search}
            onChange={(event) => {
              setSearch(event.target.value)
              setListPage(1)
            }}
          />
          <table>
            <caption>
              {page === 'Experiments'
                ? 'Experiment history'
                : page === 'Models'
                  ? 'Saved models'
                  : 'Evaluation results'}
            </caption>
            <thead>
              <tr>
                <th scope="col">{page === 'Experiments' ? 'Experiment' : 'Model'}</th>
                <th scope="col">{page === 'Models' ? 'Gestures' : 'Participant / data'}</th>
                <th scope="col">{page === 'Results' ? 'Macro F1 / accuracy' : 'Condition'}</th>
                <th scope="col">{page === 'Experiments' ? 'Status' : 'Saved'}</th>
                <th scope="col">Actions</th>
              </tr>
            </thead>
            <tbody>
              {page === 'Experiments' &&
                paged(library.runs).map((run) => (
                  <tr key={run.id}>
                    <td>
                      {run.name}
                      <small>{new Date(run.created_at).toLocaleString()}</small>
                    </td>
                    <td>
                      {run.target_participant_key ??
                        datasets.get(run.dataset_id)?.participant_key ??
                        'Source participants'}
                      <small>{datasets.get(run.dataset_id)?.name ?? 'Saved dataset'}</small>
                    </td>
                    <td>
                      {conditionName[run.condition]}
                      <small>
                        {run.budget === 0
                          ? 'Fixed model evaluation · no fitting'
                          : `${run.budget} calibration repetitions per gesture`}
                      </small>
                    </td>
                    <td>
                      <Tag
                        type={
                          run.status === 'succeeded'
                            ? 'green'
                            : ['failed', 'interrupted'].includes(run.status)
                              ? 'red'
                              : 'blue'
                        }
                      >
                        {run.status}
                      </Tag>
                    </td>
                    <td>
                      <Button
                        size="sm"
                        kind="ghost"
                        onClick={(event) => {
                          detailTrigger.current = event.currentTarget
                          setSelectedId(run.id)
                        }}
                      >
                        View experiment
                      </Button>
                    </td>
                  </tr>
                ))}
              {page === 'Models' &&
                paged(library.models).map((model) => (
                  <tr key={model.id}>
                    <td>
                      {model.name}
                      <small>
                        {model.family.toUpperCase()} · {model.feature_contract.version}
                      </small>
                    </td>
                    <td>{model.classes.map(gestureName).join(', ')}</td>
                    <td>{modelConditionName(model)}</td>
                    <td>
                      <Tag type={model.source_kind === 'synthetic' ? 'purple' : 'gray'}>
                        {model.source_kind === 'synthetic' ? 'Synthetic demo' : 'Local'}
                      </Tag>
                      <small>
                        {publicationName(
                          library.results.find((result) => result.model_id === model.id)?.run_id ??
                            model.run_id,
                        )}
                      </small>
                    </td>
                    <td>
                      <div className="row-actions">
                        <Button
                          size="sm"
                          kind="ghost"
                          onClick={(event) => {
                            detailTrigger.current = event.currentTarget
                            setSelectedId(model.id)
                          }}
                        >
                          View model
                        </Button>
                        <Button
                          size="sm"
                          kind="ghost"
                          disabled={disabled}
                          onClick={() =>
                            void onAction(() => window.myocontrol.exportResearchPackage(model.id))
                          }
                        >
                          {model.source_model_eligible &&
                          model.condition === 'source_only' &&
                          !model.parent_model_id
                            ? 'Export source package'
                            : 'Export model JSON'}
                        </Button>
                        <Button
                          size="sm"
                          kind="ghost"
                          disabled={disabled}
                          onClick={() =>
                            void onAction(async () => {
                              const selected = await window.myocontrol.request<
                                NonNullable<Status['model']>
                              >('use_research_model', {
                                model_id: model.id,
                              })
                              onUseModel(selected)
                            })
                          }
                        >
                          Use model
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              {page === 'Results' &&
                paged(library.results).map((result) => (
                  <tr key={result.id}>
                    <td>{models.get(result.model_id)?.name ?? 'Saved model'}</td>
                    <td>
                      {result.target_participant_key}
                      <small>{datasets.get(result.dataset_id)?.name ?? 'Saved dataset'}</small>
                    </td>
                    <td>
                      {percentage(result.metrics.macro_f1)} / {percentage(result.metrics.accuracy)}
                      <small>
                        {result.budget === 0
                          ? 'Fixed model evaluation · no fitting'
                          : `${result.budget} calibration repetitions per gesture`}
                      </small>
                    </td>
                    <td>
                      <Tag type={result.source_kind === 'synthetic' ? 'purple' : 'gray'}>
                        {result.source_kind === 'synthetic' ? 'Synthetic demo' : 'Local'}
                      </Tag>
                      <small>{publicationName(result.run_id)}</small>
                    </td>
                    <td>
                      <Button
                        size="sm"
                        kind="ghost"
                        onClick={(event) => {
                          detailTrigger.current = event.currentTarget
                          setSelectedId(result.id)
                        }}
                      >
                        View result
                      </Button>
                    </td>
                  </tr>
                ))}
            </tbody>
          </table>
          <Pagination
            page={listPage}
            pageSize={pageSize}
            pageSizes={[20, 50, 100]}
            totalItems={matching<unknown>(library[collection]).length}
            onChange={({ page, pageSize: nextSize }) => {
              setListPage(page)
              setPageSize(nextSize)
            }}
          />
        </div>
      )}
      {selectedId && (
        <Modal
          open={!inspectionOpen}
          passiveModal
          size="lg"
          className="research-detail-modal"
          modalHeading={
            selectedRun?.name ??
            selectedModel?.name ??
            (selectedResult
              ? `${models.get(selectedResult.model_id)?.name ?? 'Model'} evaluation`
              : 'Saved research')
          }
          selectorPrimaryFocus=".cds--modal-close"
          preventCloseOnClickOutside
          onRequestClose={closeDetails}
        >
          <div className="research-detail" aria-label="Research details">
            {detailError && (
              <InlineNotification
                kind="error"
                title="Could not load details"
                subtitle={detailError}
                hideCloseButton
              />
            )}
            {detailLoading && <InlineLoading description="Loading details…" />}
            {selectedRun?.error && (
              <InlineNotification
                kind="error"
                title="Experiment did not complete"
                subtitle={selectedRun.error}
                hideCloseButton
              />
            )}
            {(selectedRun?.source_kind ??
              selectedModel?.source_kind ??
              selectedResult?.source_kind) === 'synthetic' && (
              <p className="description">
                <Tag type="purple">Synthetic demo</Tag> These scores demonstrate the workflow; they
                do not measure recognition quality on real EMG.
              </p>
            )}
            {selectedModel && (
              <p className="description">
                {selectedModel.family.toUpperCase()} · {modelConditionName(selectedModel)} ·{' '}
                {selectedModel.classes.map(gestureName).join(', ')}
              </p>
            )}
            {selectedMetrics && (
              <>
                <p className="description">
                  {selectedEvaluation?.scope ??
                    (selectedDataset?.validation_scope === 'independent_session'
                      ? 'Evaluation on a separate capture session.'
                      : 'Held-out recordings; independent-session validity is not established.')}
                </p>
                <ResearchMetrics metrics={selectedMetrics} />
              </>
            )}
            {selectedDataset && (
              <details className="research-provenance">
                <summary>Frozen dataset: {selectedDataset.name}</summary>
                <p className="description">
                  {!selectedDataset.members?.length
                    ? 'Recording membership is unknown for this imported model; no training data have been inferred.'
                    : selectedDataset.participant_key
                      ? `Participant ${selectedDataset.participant_key}. These fixed roles preserve the calibration and test split.`
                      : 'Frozen source-training membership. Original recordings may remain on the training workstation.'}
                </p>
                <div className="table-wrap dataset-selection">
                  <table>
                    <caption>Frozen recording membership</caption>
                    <thead>
                      <tr>
                        <th scope="col">Participant</th>
                        <th scope="col">Gesture</th>
                        <th scope="col">Role / repetition</th>
                        <th scope="col">Samples</th>
                        <th scope="col">Recording</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedDataset.members?.map((member) => {
                        const recording = recordings.find((row) => row.id === member.recording_id)
                        return (
                          <tr key={`${member.role}:${member.recording_id}`}>
                            <td>{member.participant_key}</td>
                            <td>{gestureName(member.gesture)}</td>
                            <td>
                              {gestureName(member.role)} · {member.repetition}
                            </td>
                            <td>
                              {member.source_start_sample}–{member.source_end_sample}
                            </td>
                            <td>
                              {recording ? (
                                <Button kind="ghost" size="sm" onClick={() => onInspect(recording)}>
                                  Visualize member
                                </Button>
                              ) : (
                                'Not on this computer'
                              )}
                            </td>
                          </tr>
                        )
                      })}
                    </tbody>
                  </table>
                </div>
              </details>
            )}
            {(selectedEvaluation || historyOnly) && (
              <div className="research-publication">
                <div className="actions">
                  <Button
                    size="sm"
                    kind="tertiary"
                    disabled={
                      disabled ||
                      !sync.connected ||
                      ['pending', 'sending', 'synced'].includes(selectedPublication?.state ?? '')
                    }
                    onClick={() =>
                      void onAction(async () => {
                        await window.myocontrol.request('queue_research_upload', {
                          identifier: selectedEvaluation?.id ?? selectedRun!.id,
                        })
                      })
                    }
                  >
                    Sync research to workspace
                  </Button>
                  <Tag
                    type={
                      selectedPublication?.state === 'synced'
                        ? 'green'
                        : selectedPublication?.error
                          ? 'red'
                          : 'gray'
                    }
                  >
                    {publicationName(publicationRunId)}
                  </Tag>
                </div>
                <p className="description">
                  {sync.connected && historyOnly
                    ? 'Publishes this failed or interrupted run as history only. No model or evaluation is invented for an unsuccessful run.'
                    : sync.connected
                      ? 'Publishes the linked experiment, safe model JSON and precomputed evaluation report. Raw recording samples are not included in this research transfer.'
                      : 'Sign in under Cloud sync to publish this research. Local results remain available offline.'}
                </p>
                {selectedPublication?.error && <p role="alert">{selectedPublication.error}</p>}
              </div>
            )}
            {detail && (
              <details className="research-provenance">
                <summary>Reproducibility and saved data references</summary>
                <CodeSnippet type="multi" wrapText>
                  {JSON.stringify(detail, null, 2)}
                </CodeSnippet>
              </details>
            )}
          </div>
        </Modal>
      )}
    </section>
  )
}

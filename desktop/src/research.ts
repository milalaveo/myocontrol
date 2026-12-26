export type ResearchCondition = 'source_only' | 'personalised' | 'target_only'
export type ResearchFamily = 'lda' | 'svm' | 'mlp'
export type ResearchPage = 'Experiments' | 'Models' | 'Results'

export type Dataset = {
  test_only?: boolean
  id: string
  name: string
  source_kind: string
  feature_contract?: Record<string, unknown>
  validation_scope?: 'independent_session' | 'within_session'
  participant_key: string
  channels: number
  sample_rate_hz: number
  classes: string[]
  calibration_repetitions: number | Record<string, number>
  test_repetitions: number | Record<string, number>
  recording_ids: string[]
  members?: {
    recording_id: string
    participant_key: string
    gesture: string
    role: string
    repetition: number
    source_start_sample: number
    source_end_sample: number
  }[]
}

// Imported and source-only provenance snapshots need not contain local target recordings.
export type DatasetSnapshot = Partial<Dataset> &
  Pick<Dataset, 'id' | 'name' | 'source_kind' | 'classes'>

export function isTargetDataset(snapshot: DatasetSnapshot): snapshot is Dataset {
  const repetitionsPresent = (value: DatasetSnapshot['calibration_repetitions']) =>
    typeof value === 'number'
      ? Number.isInteger(value) && value > 0
      : !!value &&
        !Array.isArray(value) &&
        snapshot.classes.every((code) => Number.isInteger(value[code]) && value[code] > 0)
  return (
    Array.isArray(snapshot.recording_ids) &&
    snapshot.recording_ids.length > 0 &&
    snapshot.recording_ids.every((id) => typeof id === 'string') &&
    typeof snapshot.participant_key === 'string' &&
    snapshot.participant_key.length > 0 &&
    (snapshot.channels === 2 || snapshot.channels === 4) &&
    snapshot.sample_rate_hz === 1000 &&
    Array.isArray(snapshot.classes) &&
    snapshot.classes.length >= 2 &&
    repetitionsPresent(snapshot.calibration_repetitions) &&
    repetitionsPresent(snapshot.test_repetitions) &&
    (!snapshot.members || snapshot.members.some((member) => member.role === 'test'))
  )
}

export function isEvaluationDataset(snapshot: DatasetSnapshot): snapshot is Dataset {
  return (
    isTargetDataset(snapshot) ||
    (snapshot.test_only === true &&
      snapshot.calibration_repetitions === 0 &&
      isTargetDataset({ ...snapshot, calibration_repetitions: 1 }))
  )
}

export type ResearchRun = {
  id: string
  name: string
  kind: string
  family: string
  condition: ResearchCondition
  dataset_id: string
  target_participant_key: string | null
  budget: number
  status: string
  created_at: string
  completed_at: string | null
  error: string | null
  model_id: string | null
  result_id: string | null
  source_kind: string
}

export type ResearchModel = {
  artifact?: { components?: unknown; feature_config?: { version?: string } }
  id: string
  name: string
  created_at?: string
  run_id: string | null
  dataset_id?: string
  family: string
  source_model_eligible?: boolean
  training_provenance?: string
  provenance_status?: string
  condition: ResearchCondition | 'imported'
  classes: string[]
  feature_contract: {
    version: string
    channels?: number
    sample_rate_hz?: number
    [key: string]: unknown
  }
  parent_model_id: string | null
  sha256: string
  source_kind: string
}

export type ResearchMetrics = {
  accuracy: number
  balanced_accuracy: number
  macro_f1: number
  rest_false_activation_rate: number | null
  class_order: string[]
  confusion_matrix: number[][]
  test_windows: number
  per_class?: {
    class_code: string
    precision: number
    recall: number
    f1: number
    support: number
  }[]
}

export type ResearchResult = {
  id: string
  run_id: string
  model_id: string
  dataset_id: string
  target_participant_key: string
  budget: number
  source_kind: string
  metrics: ResearchMetrics
  scope?: string
}

export type ResearchLibrary = {
  datasets: DatasetSnapshot[]
  runs: ResearchRun[]
  models: ResearchModel[]
  results: ResearchResult[]
}

export const emptyResearch: ResearchLibrary = { datasets: [], runs: [], models: [], results: [] }
export const conditionName: Record<ResearchCondition | 'imported', string> = {
  source_only: 'Source model',
  personalised: 'Personalised',
  target_only: 'Target-only',
  imported: 'Imported · provenance not registered',
}
export const unknownTraining = (model: ResearchModel) =>
  model.condition === 'imported' ||
  model.training_provenance === 'unknown' ||
  model.provenance_status === 'unknown'
export const modelConditionName = (model: ResearchModel) =>
  unknownTraining(model) ? 'Imported · training provenance unknown' : conditionName[model.condition]
export const gestureName = (code: string) => code.replaceAll('_', ' ')
export const percentage = (value: number | null | undefined) =>
  value == null || !Number.isFinite(value) ? 'Not applicable' : `${(value * 100).toFixed(1)}%`

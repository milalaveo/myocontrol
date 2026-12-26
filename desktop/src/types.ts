export type CalibrationAssessment = {
  participant_key: string
  class_order: string[]
  confusion_matrix: number[][]
  accuracy: number
  balanced_accuracy: number
  rest_false_activation_rate: number
  train_repetitions: Record<string, number>
  test_repetitions: Record<string, number>
  test_windows: number
  scope: string
}
export type UpdateStatus = import('../electron/update-controller.js').UpdateStatus
export type Metadata = {
  sample_rate_hz: number
  channel_map: number[]
  source_kind: string
  source_name: string
  units: string
}
export type Recording = {
  id: string
  display_name?: string | null
  metadata: Metadata
  participant_key: string
  purpose: string
  gesture: string | null
  created_at: string
  status: string
  sample_count: number
  sha256?: string
  operator_id: string | null
  session_id?: string | null
  dataset_role?: string | null
}
export type SyncEntry = {
  id: string
  recording_id: string
  state: string
  attempts: number
  error: string | null
}
export type ResearchSyncEntry = {
  id: string
  run_id: string
  operator_id: string
  state: string
  attempts: number
  next_attempt: number
  error: string | null
  receipt?: unknown
}
export type SyncStatus = {
  connected: boolean
  operator_id: string | null
  entries: SyncEntry[]
  research_entries?: ResearchSyncEntry[]
}
export type Status = {
  rest_reference?: {
    id: string
    recording_id: string
    participant_key: string
    setup_id: string
    device: string
    hand: string
    windows: number
  } | null
  state: string
  mode: string | null
  recording_id: string | null
  recording_draft_id?: string | null
  recording_active?: boolean
  guided_session?: { status: string } | null
  sample_count: number
  command: string
  message: string
  recognition: string
  metadata?: Metadata
  model: {
    condition?: string | null
    requires_rest?: boolean
    rest_ready?: boolean
    name: string
    channels: number
    sample_rate_hz: number
    classes: string[]
    calibration?: CalibrationAssessment | null
  } | null
  cloud: SyncStatus
}
export type Signal = {
  recording_id: string | null
  start_sample: number
  sample_stride: number
  sample_rate_hz: number
  channel_map: number[]
  samples: number[][]
  sample_count: number
}
export type Identity = {
  connected: boolean
  operator_id?: string
  display_name?: string
  base?: string
  persisted?: boolean
}
export type RuntimeEvent = { event: string; data: unknown }
export type Library = {
  items: Recording[]
  calibration: {
    participant_key: string
    gesture: string
    sample_rate_hz: number
    channel_map: number[]
    units: string
    repetitions: number
    seconds: number
  }[]
}
declare global {
  interface Window {
    myocontrol: {
      request<T = unknown>(method: string, params?: Record<string, unknown>): Promise<T>
      subscribe(callback: (event: RuntimeEvent) => void): () => void
      importRecording(participantKey: string): Promise<Recording | null>
      importDemo(): Promise<Recording>
      importModel(): Promise<unknown>
      importResearchPackage(): Promise<unknown>
      exportResearchPackage(modelId: string): Promise<unknown>
      exportRecording(identifier: string): Promise<unknown>
      restart(): Promise<Status>
      identity(): Promise<Identity>
      login(body: { base: string; email: string; password: string }): Promise<Identity>
      logout(): Promise<Identity>
      sensorSelection(): Promise<{ address: string; label: string } | null>
      selectSensor(value: { address: string; label: string }): Promise<void>
      openBluetoothSettings(): Promise<void>
      updateStatus(): Promise<UpdateStatus>
      checkUpdates(): Promise<UpdateStatus>
      installUpdate(): Promise<UpdateStatus>
      subscribeUpdates(callback: (status: UpdateStatus) => void): () => void
    }
  }
}

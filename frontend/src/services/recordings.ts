import { ApiError, requestJson } from './http'
import type { LabelledInterval, Recording, RecordingPage, RecordingPreview } from '../types/cloud'
import { PAGE_SIZE } from './registry'

export async function listRecordings(offset: number, signal: AbortSignal): Promise<RecordingPage> {
  try {
    const page = await requestJson<{
      items: (Recording & { original_sample_count: number | null; available_end_sample: number })[]
      next_offset: number | null
    }>(`cloud/v1/recordings/library?limit=${PAGE_SIZE}&offset=${offset}`, { signal })
    return {
      ...page,
      items: page.items.map((row) => ({
        ...row,
        is_original: true,
        original_signal_key: row.id,
        local_recording_id: row.id,
        sample_count: row.original_sample_count ?? row.available_end_sample,
        original_start_sample: 0,
        original_end_sample: row.available_end_sample,
        channel_count: row.channel_map.length,
      })),
    }
  } catch (error) {
    // Older deployments expose transport parts only; do not disguise those as whole recordings.
    if (!(error instanceof ApiError) || error.status !== 404) throw error
    return requestJson<RecordingPage>(`cloud/v1/recordings?limit=${PAGE_SIZE}&offset=${offset}`, {
      signal,
    })
  }
}

export function recordingPreview(id: string, signal: AbortSignal) {
  return requestJson<RecordingPreview>(
    `cloud/v1/recordings/library/${encodeURIComponent(id)}/preview`,
    { signal },
  )
}

export function recordingDetail(id: string, signal: AbortSignal) {
  return requestJson<RecordingPreview['recording'] & { segments: LabelledInterval[] }>(
    `cloud/v1/recordings/library/${encodeURIComponent(id)}`,
    { signal },
  )
}

export async function downloadRecording(id: string, signal: AbortSignal, original = false) {
  let recording: unknown
  if (original) {
    const detail = await requestJson<
      RecordingPreview['recording'] & {
        original_sample_count: number
        original_sha256: string
        segments: LabelledInterval[]
      }
    >(`cloud/v1/recordings/library/${encodeURIComponent(id)}`, { signal })
    if (detail.completeness !== 'complete' || detail.original_sample_count > 1_000_000)
      throw new Error(
        'Browser export requires a complete recording of at most one million samples.',
      )
    const samples: number[][] = []
    let start: number | null = 0
    let metadata = {}
    while (start !== null) {
      const window: {
        samples: number[][]
        next_start_sample: number | null
        start_sample: number
        end_sample: number
      } & Record<string, unknown> = await requestJson(
        `cloud/v1/recordings/library/${encodeURIComponent(id)}/signal?start_sample=${start}&limit=10000`,
        { signal },
      )
      if (
        window.recording_id !== id ||
        window.start_sample !== samples.length ||
        window.end_sample !== samples.length + window.samples.length
      )
        throw new Error('The server returned a discontinuous recording. Please retry.')
      if (samples.length + window.samples.length > 1_000_000)
        throw new Error('This recording exceeds the browser export limit. Download it in Desktop.')
      samples.push(...window.samples)
      const {
        samples: _samples,
        next_start_sample,
        start_sample: _start,
        end_sample: _end,
        ...rest
      } = window
      metadata = rest
      if (next_start_sample !== null && next_start_sample <= start)
        throw new Error('The server returned an invalid recording range.')
      start = next_start_sample
    }
    if (samples.length !== detail.original_sample_count)
      throw new Error('The download did not contain the full original recording.')
    const segments = detail.segments.map((segment, index) => ({
      gesture: segment.gesture_code,
      start_sample: segment.start_sample,
      end_sample: segment.end_sample,
      repetition: segment.repetition ?? index + 1,
      role: segment.role ?? 'research',
    }))
    const gestures = new Set(segments.map((segment) => segment.gesture))
    const wholeLabelled =
      gestures.size === 1 &&
      segments[0]?.start_sample === 0 &&
      segments.every(
        (segment, index) => index === 0 || segment.start_sample === segments[index - 1].end_sample,
      ) &&
      segments.at(-1)?.end_sample === samples.length
    const candidate = wholeLabelled ? [...gestures][0] : null
    const gesture =
      detail.original_recording_status === 'completed' &&
      candidate &&
      ['rest', 'fist', 'finger_spread', 'wrist_flexion', 'wrist_extension'].includes(candidate)
        ? candidate
        : null
    recording = {
      ...metadata,
      format: 'myocontrol-signal-v1',
      recording_id: id,
      participant_key: detail.source_participant_key,
      original_sha256: detail.original_sha256,
      status: detail.original_recording_status ?? 'completed',
      purpose: gesture ? 'calibration' : 'research',
      gesture,
      segments,
      samples,
    }
  } else
    recording = await requestJson<unknown>(`cloud/v1/recordings/${encodeURIComponent(id)}/signal`, {
      signal,
    })
  const url = URL.createObjectURL(
    new Blob([JSON.stringify(recording)], { type: 'application/json' }),
  )
  const link = document.createElement('a')
  link.href = url
  link.download = `recording-${id}.json`
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

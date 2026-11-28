import { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Button,
  Checkbox,
  Form,
  InlineLoading,
  Pagination,
  Select,
  SelectItem,
  Tag,
  TextInput,
  Tile,
} from '@carbon/react'
import { useAuth } from '../context/AuthContext'
import ErrorNotice from '../components/ErrorNotice'
import { ApiError, errorMessage, requestJson } from '../services/http'
import { listRecordings } from '../services/recordings'
import type { Recording } from '../types/cloud'
import { readable } from '../utils/format'

type Specification = {
  format: 'myocontrol-source-job-v1'
  family: string
  name: string
  recording_ids: string[]
  parameters: Record<string, number>
  seed: number
}
interface Job {
  id: string
  status: string
  specification: Specification
  phase?: string | null
  created_at: string
  error: string | null
  receipt: { model_ids: string[] } | null
}

export default function WorkstationJobsPage() {
  const { expireSession } = useAuth()
  const [jobs, setJobs] = useState<Job[]>([])
  const [rows, setRows] = useState<Recording[]>([])
  const [selected, setSelected] = useState<string[]>([])
  const [name, setName] = useState('Source model')
  const [family, setFamily] = useState('lda')
  const [offset, setOffset] = useState(0)
  const [next, setNext] = useState<number | null>(null)
  const [recordingOffset, setRecordingOffset] = useState(0)
  const [recordingNext, setRecordingNext] = useState<number | null>(null)
  const [refresh, setRefresh] = useState(0)
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const pendingSubmission = useRef<{ fingerprint: string; key: string } | null>(null)

  const failure = useCallback(
    (cause: unknown) => {
      if (cause instanceof ApiError && cause.status === 401) expireSession()
      else setError(errorMessage(cause))
    },
    [expireSession],
  )

  useEffect(() => {
    document.title = 'Workstation jobs · MyoControl'
    const controller = new AbortController()
    setLoading(true)
    Promise.all([
      requestJson<{ items: Job[]; next_offset: number | null }>(
        `cloud/v1/research-jobs?limit=25&offset=${offset}`,
        { signal: controller.signal },
      ),
      listRecordings(recordingOffset, controller.signal),
    ])
      .then(([page, recordings]) => {
        setJobs(page.items)
        setNext(page.next_offset)
        setRows(recordings.items)
        setRecordingNext(recordings.next_offset)
        setError('')
      })
      .catch((cause) => {
        if (!controller.signal.aborted) failure(cause)
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false)
      })
    return () => controller.abort()
  }, [offset, recordingOffset, refresh, failure])

  useEffect(() => {
    if (!jobs.some((job) => ['queued', 'running'].includes(job.status))) return
    const timer = setTimeout(() => setRefresh((value) => value + 1), 5000)
    return () => clearTimeout(timer)
  }, [jobs])

  async function submit(specification: Specification, retryOfId?: string) {
    setBusy(true)
    setError('')
    try {
      const fingerprint = JSON.stringify({ specification, retryOfId })
      if (pendingSubmission.current?.fingerprint !== fingerprint)
        pendingSubmission.current = { fingerprint, key: crypto.randomUUID() }
      await requestJson('cloud/v1/research-jobs', {
        method: 'POST',
        body: JSON.stringify({
          submission_key: pendingSubmission.current!.key,
          specification,
          ...(retryOfId ? { retry_of_id: retryOfId } : {}),
        }),
      })
      pendingSubmission.current = null
      setSelected([])
      setOffset(0)
      setRefresh((value) => value + 1)
    } catch (cause) {
      failure(cause)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <p>
        <Link className="text-link" to="/experiments">
          Back to experiments
        </Link>
      </p>
      <div className="page-heading">
        <div>
          <span className="eyebrow">EXPERIMENTS</span>
          <h1>Workstation jobs</h1>
          <p className="supporting-text">
            Prepare general source models on your connected training workstation. The cloud stores
            and coordinates jobs; fitting runs on that computer.
          </p>
        </div>
        <Button
          size="sm"
          kind="tertiary"
          disabled={loading || busy}
          onClick={() => setRefresh((value) => value + 1)}
        >
          Refresh
        </Button>
      </div>
      {error && <ErrorNotice message={error} />}
      <Tile>
        <h2>Train a source model</h2>
        <p className="supporting-text">
          Select completed labelled whole repetitions covering Rest, Fist and Finger spread. Use
          source participants distinct from the participant you will calibrate or test. When no
          workstation is connected, the job remains queued.
        </p>
        <Form
          onSubmit={(event) => {
            event.preventDefault()
            void submit({
              format: 'myocontrol-source-job-v1',
              family,
              name: name.trim(),
              recording_ids: selected,
              parameters: {},
              seed: 7,
            })
          }}
        >
          <div className="job-form-fields">
            <TextInput
              id="source-job-name"
              labelText="Model name"
              value={name}
              maxLength={160}
              required
              onChange={(event) => setName(event.target.value)}
            />
            <Select
              id="source-job-family"
              labelText="Model family"
              value={family}
              onChange={(event) => setFamily(event.target.value)}
            >
              {['lda', 'svm', 'mlp'].map((item) => (
                <SelectItem key={item} value={item} text={item.toUpperCase()} />
              ))}
            </Select>
          </div>
          <fieldset className="job-recordings">
            <legend>Source recordings ({selected.length} selected)</legend>
            {rows.length === 0 && (
              <p>No recordings available. Sync labelled source repetitions from Desktop first.</p>
            )}
            {rows.map((row) => (
              <Checkbox
                key={row.id}
                id={`source-${row.id}`}
                labelText={`${row.source_participant_key} · ${row.gesture_codes?.length ? row.gesture_codes.map(readable).join(', ') : 'Labels not supplied'} · ${row.source_name} · ${(row.sample_count / row.sample_rate_hz).toFixed(1)} s${row.received_at ? ` · ${new Date(row.received_at).toLocaleString()}` : ''}${(row.gesture_codes?.length ?? 0) > 1 ? ' · split into whole repetitions in Desktop first' : ''}${row.original_recording_status === 'completed' ? '' : ' · capture completion not confirmed'}`}
                checked={selected.includes(row.id)}
                disabled={
                  busy ||
                  !row.is_original ||
                  row.completeness !== 'complete' ||
                  row.gesture_codes?.length !== 1 ||
                  !['rest', 'fist', 'finger_spread'].includes(row.gesture_codes[0]) ||
                  row.original_recording_status !== 'completed'
                }
                onChange={(_, { checked }) =>
                  setSelected((values) =>
                    checked ? [...values, row.id] : values.filter((id) => id !== row.id),
                  )
                }
              />
            ))}
          </fieldset>
          <div className="actions">
            <Button
              type="button"
              size="sm"
              kind="ghost"
              disabled={recordingOffset === 0 || loading}
              onClick={() => setRecordingOffset(Math.max(0, recordingOffset - 25))}
            >
              Previous recordings
            </Button>
            <Button
              type="button"
              size="sm"
              kind="ghost"
              disabled={recordingNext === null || loading}
              onClick={() => setRecordingOffset(recordingNext!)}
            >
              More recordings
            </Button>
            <Button type="submit" size="sm" disabled={busy || selected.length < 3 || !name.trim()}>
              {busy ? 'Submitting…' : 'Queue source training'}
            </Button>
          </div>
        </Form>
      </Tile>
      {loading && <InlineLoading description="Loading workstation jobs…" />}
      <Tile>
        <h2>Job history</h2>
        <div className="table-scroll">
          <table className="recording-labels">
            <caption>Source training jobs</caption>
            <thead>
              <tr>
                <th>Model</th>
                <th>Status</th>
                <th>Details</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id}>
                  <td>
                    {job.specification.name}
                    <small>
                      {job.specification.family.toUpperCase()} ·{' '}
                      {job.specification.recording_ids.length} recordings
                    </small>
                  </td>
                  <td>
                    <Tag
                      type={
                        job.status === 'succeeded'
                          ? 'green'
                          : job.status === 'failed' || job.status === 'interrupted'
                            ? 'red'
                            : 'gray'
                      }
                    >
                      {job.status}
                    </Tag>
                  </td>
                  <td>
                    {job.error ??
                      (job.status === 'queued' ? 'Waiting for a workstation' : (job.phase ?? ''))}
                  </td>
                  <td>
                    {job.receipt?.model_ids.map((id) => (
                      <p key={id}>
                        <Link className="text-link" to={`/models/${id}`}>
                          Open saved model
                        </Link>
                      </p>
                    ))}
                    {['failed', 'interrupted'].includes(job.status) && (
                      <Button
                        size="sm"
                        kind="ghost"
                        disabled={busy}
                        onClick={() => void submit(job.specification, job.id)}
                      >
                        Retry as new job
                      </Button>
                    )}
                  </td>
                </tr>
              ))}
              {!loading && jobs.length === 0 && (
                <tr>
                  <td colSpan={4}>No workstation jobs yet.</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <Pagination
          page={Math.floor(offset / 25) + 1}
          pageSize={25}
          pageSizes={[25]}
          totalItems={next === null ? offset + jobs.length : offset + 26}
          onChange={({ page }) => setOffset((page - 1) * 25)}
        />
      </Tile>
    </>
  )
}

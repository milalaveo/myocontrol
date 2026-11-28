import { useEffect, useState } from 'react'
import { Button, InlineLoading, InlineNotification, Tag, Tile } from '@carbon/react'
import { Download, Renew } from '@carbon/icons-react'

type CloudRecording = {
  id: string
  source_participant_key: string
  source_kind: string
  source_name: string
  sample_rate_hz: number
  channel_map: number[]
  units: string
  original_sample_count: number | null
  received_samples: number
  completeness: string
  original_recording_status?: 'completed' | 'stopped' | 'unknown'
  part_count: number
}
type CloudPage = { items: CloudRecording[]; next_offset: number | null }
type Props = {
  connected: boolean
  operatorId: string | null
  disabled: boolean
  onAction: (operation: () => Promise<unknown>) => Promise<void>
  onDownloaded: () => void
}

export default function CloudRecordings({
  connected,
  operatorId,
  disabled,
  onAction,
  onDownloaded,
}: Props) {
  const [page, setPage] = useState<CloudPage>({ items: [], next_offset: null })
  const [offset, setOffset] = useState(0)
  const [history, setHistory] = useState<number[]>([])
  const [attempt, setAttempt] = useState(0)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    setOffset(0)
    setHistory([])
    setPage({ items: [], next_offset: null })
  }, [operatorId])
  useEffect(() => {
    if (!connected) return
    let current = true
    setLoading(true)
    setError('')
    void window.myocontrol
      .request<CloudPage>('list_cloud_recordings', { offset })
      .then((result) => {
        if (current) setPage(result)
      })
      .catch((failure: unknown) => {
        if (current)
          setError(
            failure instanceof Error ? failure.message : 'Could not load workspace recordings',
          )
      })
      .finally(() => {
        if (current) setLoading(false)
      })
    return () => {
      current = false
    }
  }, [connected, operatorId, offset, attempt])
  if (!connected)
    return (
      <Tile className="research-empty">
        <h2>Connect to your workspace</h2>
        <p>
          Sign in under Cloud sync to browse and download your saved recordings. Local recordings
          remain available offline.
        </p>
      </Tile>
    )
  return (
    <section aria-label="Workspace recordings">
      <div className="actions">
        <Button
          kind="ghost"
          size="sm"
          renderIcon={Renew}
          disabled={loading || disabled}
          onClick={() => setAttempt((value) => value + 1)}
        >
          Refresh workspace recordings
        </Button>
      </div>
      {loading && <InlineLoading description="Loading workspace recordings…" />}
      {error && (
        <InlineNotification
          kind="error"
          title="Workspace recordings unavailable"
          subtitle={error}
          hideCloseButton
        />
      )}
      {!loading && !error && !page.items.length ? (
        <Tile className="research-empty">
          <h2>No workspace recordings yet</h2>
          <p>Sync a local recording using the same operator account to make it available here.</p>
        </Tile>
      ) : (
        page.items.length > 0 && (
          <div className="table-wrap">
            <table>
              <caption>Recordings saved in your workspace</caption>
              <thead>
                <tr>
                  <th scope="col">Participant / source</th>
                  <th scope="col">Signal</th>
                  <th scope="col">Available data</th>
                  <th scope="col">Actions</th>
                </tr>
              </thead>
              <tbody>
                {page.items.map((row) => (
                  <tr key={row.id}>
                    <td>
                      {row.source_participant_key}
                      <small>{row.source_name}</small>
                      <Tag type={row.source_kind === 'synthetic' ? 'purple' : 'gray'}>
                        {row.source_kind === 'synthetic' ? 'Synthetic demo' : row.source_kind}
                      </Tag>
                    </td>
                    <td>
                      {row.channel_map.length} channels · {row.sample_rate_hz} Hz
                      <small>{row.units}</small>
                    </td>
                    <td>
                      {row.completeness === 'complete'
                        ? 'Complete upload'
                        : row.completeness === 'partial'
                          ? 'Partial upload'
                          : 'Upload completeness unknown'}
                      <small>Capture: {row.original_recording_status ?? 'unknown'}</small>
                      <small>
                        {row.received_samples.toLocaleString()} /{' '}
                        {row.original_sample_count?.toLocaleString() ?? 'unknown total'} samples ·{' '}
                        {row.part_count} uploaded parts
                      </small>
                    </td>
                    <td>
                      <Button
                        size="sm"
                        kind="ghost"
                        renderIcon={Download}
                        disabled={
                          disabled ||
                          loading ||
                          row.completeness !== 'complete' ||
                          row.original_sample_count == null ||
                          row.original_sample_count > 1000000
                        }
                        onClick={() =>
                          void onAction(async () => {
                            await window.myocontrol.request('download_cloud_recording', {
                              recording_id: row.id,
                            })
                            onDownloaded()
                          })
                        }
                      >
                        Download to this computer
                      </Button>
                      {row.original_sample_count != null && row.original_sample_count > 1000000 && (
                        <small>
                          This recording exceeds the current one-million-sample download limit.
                        </small>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )
      )}
      <div className="actions">
        <Button
          kind="ghost"
          size="sm"
          disabled={!history.length || loading}
          onClick={() => {
            setOffset(history[history.length - 1])
            setHistory((values) => values.slice(0, -1))
          }}
        >
          Previous recordings
        </Button>
        <Button
          kind="ghost"
          size="sm"
          disabled={page.next_offset == null || loading}
          onClick={() => {
            setHistory((values) => [...values, offset])
            setOffset(page.next_offset!)
          }}
        >
          Next recordings
        </Button>
      </div>
    </section>
  )
}

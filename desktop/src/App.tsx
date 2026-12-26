import { Fragment, useCallback, useEffect, useState } from 'react'
import {
  Button,
  Form,
  Header,
  HeaderName,
  InlineLoading,
  InlineNotification,
  PasswordInput,
  Pagination,
  Select,
  SelectItem,
  Tag,
  TextInput,
  Tile,
} from '@carbon/react'
import {
  ChartEvaluation,
  Chemistry,
  Cloud,
  DataBase,
  MachineLearningModel,
  Play,
  Recording as RecordingIcon,
} from '@carbon/icons-react'
import UpdatePanel from './components/UpdatePanel'
import ModelPicker from './components/ModelPicker'
import RecordingInspector from './components/RecordingInspector'
import ResearchWorkspace from './components/ResearchWorkspace'
import AcquisitionWorkspace from './components/AcquisitionWorkspace'
import PersonalisationWorkspace from './components/PersonalisationWorkspace'
import CloudRecordings from './components/CloudRecordings'
import type { ResearchPage } from './research'
import type { Identity, Library, Recording, Signal, Status, SyncStatus } from './types'
import { readLibraryPages } from './library-pages'

const emptyLibrary: Library = { items: [], calibration: [] }
const message = (error: unknown) =>
  error instanceof Error
    ? error.message.replace(/^Error invoking remote method '[^']+': Error: /, '')
    : 'The local operation failed'

export default function App() {
  const [page, setPage] = useState('Acquisition')
  const pageTitle =
    page === 'Acquisition' ? 'Control' : page === 'Personalisation' ? 'Train a model' : page
  const [learningPath, setLearningPath] = useState<'target_only' | 'personalised'>('personalised')
  const [experimentDatasetId, setExperimentDatasetId] = useState('')
  const [acquisitionMode, setAcquisitionMode] = useState<'record' | 'recognition'>('recognition')
  useEffect(() => {
    window.scrollTo({ top: 0, left: 0 })
  }, [page, acquisitionMode])
  const [status, setStatus] = useState<Status | null>(null)
  const [library, setLibrary] = useState<Library>(emptyLibrary)
  const [signal, setSignal] = useState<Signal | null>(null)
  const [prediction, setPrediction] = useState<{ gesture: string; processing_ms: number } | null>(
    null,
  )
  const [sync, setSync] = useState<SyncStatus>({ connected: false, operator_id: null, entries: [] })
  const [identity, setIdentity] = useState<Identity>({ connected: false })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [choosingModel, setChoosingModel] = useState(false)
  const [participant, setParticipant] = useState('participant-001')
  const [address, setAddress] = useState('')
  const [channels, setChannels] = useState(4)
  const [duration, setDuration] = useState(10)
  const [rate, setRate] = useState('1000')
  const [base, setBase] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [inspecting, setInspecting] = useState<Recording | null>(null)
  const [recordingScope, setRecordingScope] = useState<'local' | 'cloud'>('local')
  const [recordingSearch, setRecordingSearch] = useState('')
  const [recordingSource, setRecordingSource] = useState('all')
  const [recordingSession, setRecordingSession] = useState('all')
  const [recordingPage, setRecordingPage] = useState(1)
  const [recordingPageSize, setRecordingPageSize] = useState(20)
  const sessions = Array.from(
    new Map(
      library.items.filter((row) => row.session_id).map((row) => [row.session_id!, row]),
    ).entries(),
  )
  const shownRecordings = library.items.filter(
    (row) =>
      (recordingSource === 'all' || row.metadata.source_kind === recordingSource) &&
      (recordingSession === 'all' || (row.session_id ?? 'unregistered') === recordingSession) &&
      `${row.display_name ?? ''} ${row.participant_key} ${row.gesture ?? ''} ${row.metadata.source_name} ${row.id}`
        .toLowerCase()
        .includes(recordingSearch.trim().toLowerCase()),
  )
  const active = !!status && ['connecting', 'running', 'paused', 'stopping'].includes(status.state)
  useEffect(() => {
    setRecordingPage(1)
  }, [recordingSearch, recordingSource, recordingSession])
  const refresh = useCallback(async () => {
    const [nextStatus, nextLibrary, nextIdentity] = await Promise.all([
      window.myocontrol.request<Status>('status'),
      window.myocontrol.request<Library>('recordings'),
      window.myocontrol.identity(),
    ])
    setStatus(nextStatus)
    const allRecordings = await readLibraryPages<Recording>('recording_page')
    setLibrary({ ...nextLibrary, items: allRecordings })
    setSync(nextStatus.cloud)
    setIdentity(nextIdentity)
  }, [])
  const act = async (operation: () => Promise<unknown>) => {
    setBusy(true)
    setError('')
    try {
      await operation()
      await refresh()
    } catch (failure) {
      setError(message(failure))
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    void refresh().catch((failure) => setError(message(failure)))
    return window.myocontrol.subscribe((event) => {
      if (event.event === 'status') {
        const next = event.data as Status
        setStatus(next)
        if (next.state === 'connecting') {
          setSignal(null)
          setPrediction(null)
        }
        if (next.state !== 'running') setPrediction(null)
      }
      if (event.event === 'signal') setSignal(event.data as Signal)
      if (event.event === 'prediction')
        setPrediction(event.data as { gesture: string; processing_ms: number })
      if (event.event === 'sync') setSync(event.data as SyncStatus)
      if (event.event === 'recordings' || event.event === 'cloud')
        void refresh().catch((failure) => setError(message(failure)))
      if (event.event === 'runtime-error') {
        setError('Local runtime stopped. Restart it to recover saved recordings.')
        setStatus(null)
        setPrediction(null)
      }
    })
  }, [refresh])
  return (
    <>
      <Header aria-label="MyoControl">
        <HeaderName prefix="MyoControl">Desktop</HeaderName>
        <div className="header-meta">Local signal workspace</div>
      </Header>
      <aside className="navigation" aria-label="Workspace navigation">
        <p className="nav-label">WORKSPACE</p>
        {[
          ['Acquisition', RecordingIcon],
          ['Personalisation', MachineLearningModel],
          ['Recordings', DataBase],
          ['Experiments', Chemistry],
          ['Models', MachineLearningModel],
          ['Results', ChartEvaluation],
          ['Cloud sync', Cloud],
        ].map(([label, Icon]) => {
          const name = label as string
          const Symbol = Icon as typeof Cloud
          return (
            <Fragment key={name}>
              {name === 'Experiments' && (
                <p className="nav-label nav-label--secondary">RESEARCH &amp; LIBRARY</p>
              )}
              <button
                className={
                  page === name || (page === 'Replay' && name === 'Recordings') ? 'selected' : ''
                }
                key={name}
                onClick={() => setPage(name)}
                aria-current={
                  page === name || (page === 'Replay' && name === 'Recordings') ? 'page' : undefined
                }
              >
                <Symbol size={20} />
                {name === 'Acquisition'
                  ? 'Control'
                  : name === 'Personalisation'
                    ? 'Train a model'
                    : name}
              </button>
            </Fragment>
          )
        })}
        <div className="nav-footer">
          <Tag type={status ? 'green' : 'red'}>
            {status ? 'Runtime connected' : 'Runtime unavailable'}
          </Tag>
          <p>Capture and recognition run on this computer.</p>
          <UpdatePanel active={active || busy} />
        </div>
      </aside>
      <main>
        <div className="page-heading">
          <div>
            <p className="eyebrow">MyoControl / {pageTitle}</p>
            <h1>{pageTitle}</h1>
          </div>
          <Tag type={active ? 'blue' : 'gray'}>{status?.state ?? 'offline'}</Tag>
        </div>
        {error && (
          <InlineNotification
            kind="error"
            title="Operation failed"
            subtitle={error}
            onCloseButtonClick={() => setError('')}
          />
        )}
        {!status && (
          <Button
            kind="secondary"
            onClick={() => void act(() => window.myocontrol.restart())}
            disabled={busy}
          >
            Restart local runtime
          </Button>
        )}
        {busy && <InlineLoading description="Processing…" />}
        {['Experiments', 'Models', 'Results'].includes(page) && (
          <ResearchWorkspace
            status={status}
            inspectionOpen={!!inspecting}
            page={page as ResearchPage}
            initialDatasetId={experimentDatasetId}
            disabled={active || busy || !status}
            sync={sync}
            recordings={library.items}
            onInspect={setInspecting}
            onAction={act}
            onChooseModel={() => setChoosingModel(true)}
            onUseModel={(model) => {
              setChannels(model.channels)
              setRate(String(model.sample_rate_hz))
              setAcquisitionMode('recognition')
              setPage('Acquisition')
            }}
          />
        )}
        {(page === 'Acquisition' || page === 'Replay') && (
          <AcquisitionWorkspace
            mode={acquisitionMode}
            onModeChange={setAcquisitionMode}
            replay={page === 'Replay'}
            onExitReplay={() => setPage('Recordings')}
            status={status}
            signal={signal}
            prediction={prediction}
            participant={participant}
            onParticipantChange={setParticipant}
            address={address}
            onAddressChange={setAddress}
            channels={channels}
            onChannelsChange={setChannels}
            rate={rate}
            onRateChange={setRate}
            duration={duration}
            onDurationChange={setDuration}
            busy={busy}
            disabled={!status}
            onAction={act}
            onChooseModel={() => setChoosingModel(true)}
            onOpenRecordings={() => setPage('Recordings')}
            onLearn={(path) => {
              setLearningPath(path)
              setPage('Personalisation')
            }}
          />
        )}
        {page === 'Personalisation' && (
          <PersonalisationWorkspace
            status={status}
            path={learningPath}
            onPathChange={setLearningPath}
            onReadyModel={() => {
              setAcquisitionMode('recognition')
              setPage('Acquisition')
              setChoosingModel(true)
            }}
            address={address}
            onAddressChange={setAddress}
            participant={participant}
            onParticipantChange={setParticipant}
            channels={channels}
            onChannelsChange={setChannels}
            rate={Number(rate)}
            onRateChange={(value) => setRate(String(value))}
            disabled={active || busy || !status}
            recordings={library.items}
            onAction={act}
            onChooseModel={() => setChoosingModel(true)}
            onOpenExperiments={(datasetId) => {
              setExperimentDatasetId(datasetId ?? '')
              setPage('Experiments')
            }}
            onInspect={setInspecting}
            onUseModel={(model) => {
              setChannels(model.channels)
              setRate(String(model.sample_rate_hz))
              setAcquisitionMode('recognition')
              setPage('Acquisition')
            }}
          />
        )}
        {page === 'Recordings' && (
          <>
            <div className="actions">
              <Button
                disabled={active || busy}
                onClick={() => void act(() => window.myocontrol.importRecording(participant))}
              >
                Import signal JSON
              </Button>

              <Button
                kind="ghost"
                disabled={active || busy || !status}
                onClick={() => setPage('Experiments')}
              >
                Open research workspace
              </Button>
            </div>
            <div className="actions" aria-label="Recording location">
              <Button
                size="sm"
                kind={recordingScope === 'local' ? 'primary' : 'tertiary'}
                onClick={() => setRecordingScope('local')}
                aria-pressed={recordingScope === 'local'}
              >
                On this computer
              </Button>
              <Button
                size="sm"
                kind={recordingScope === 'cloud' ? 'primary' : 'tertiary'}
                onClick={() => setRecordingScope('cloud')}
                aria-pressed={recordingScope === 'cloud'}
              >
                In workspace
              </Button>
            </div>
            {recordingScope === 'cloud' ? (
              <CloudRecordings
                connected={sync.connected}
                operatorId={sync.operator_id}
                disabled={active || busy || !status}
                onAction={act}
                onDownloaded={() => setRecordingScope('local')}
              />
            ) : (
              <>
                <p className="description">
                  Recordings are saved in this computer’s application profile. Originals retain
                  their sample rate, channel count and source identity.
                </p>
                <div className="recording-filters">
                  <TextInput
                    id="recording-search"
                    labelText="Search recordings"
                    placeholder="Participant, gesture or source"
                    value={recordingSearch}
                    onChange={(event) => setRecordingSearch(event.target.value)}
                  />
                  <Select
                    id="recording-source-filter"
                    labelText="Recording source"
                    value={recordingSource}
                    onChange={(event) => setRecordingSource(event.target.value)}
                  >
                    <SelectItem value="all" text="All sources" />
                    <SelectItem value="device" text="Device recordings" />
                    <SelectItem value="dataset" text="Dataset recordings" />
                    <SelectItem value="synthetic" text="Synthetic demo" />
                  </Select>
                  <Select
                    id="recording-session-filter"
                    labelText="Recording session"
                    value={recordingSession}
                    onChange={(event) => setRecordingSession(event.target.value)}
                  >
                    <SelectItem value="all" text="All sessions" />
                    <SelectItem value="unregistered" text="Unregistered sessions" />
                    {sessions.map(([id, row]) => (
                      <SelectItem
                        key={id}
                        value={id}
                        text={`${row.participant_key} · ${new Date(row.created_at).toLocaleString()}`}
                      />
                    ))}
                  </Select>
                </div>
                <div className="table-wrap">
                  <table>
                    <caption>Local recordings ({shownRecordings.length})</caption>
                    <thead>
                      <tr>
                        {['Recording / participant', 'Source', 'Signal', 'Status', 'Actions'].map(
                          (label) => (
                            <th key={label}>{label}</th>
                          ),
                        )}
                      </tr>
                    </thead>
                    <tbody>
                      {shownRecordings
                        .slice(
                          (recordingPage - 1) * recordingPageSize,
                          recordingPage * recordingPageSize,
                        )
                        .map((row) => (
                          <tr key={row.id}>
                            <td>
                              {row.display_name || new Date(row.created_at).toLocaleString()}
                              <small>
                                {row.participant_key} · {row.purpose}
                                {row.gesture ? ` / ${row.gesture}` : ''}
                              </small>
                            </td>
                            <td>
                              <Tag
                                type={row.metadata.source_kind === 'synthetic' ? 'purple' : 'gray'}
                              >
                                {row.metadata.source_kind}
                              </Tag>
                            </td>
                            <td>
                              {row.metadata.channel_map.length} channels ·{' '}
                              {row.metadata.sample_rate_hz} Hz
                              <small>
                                {(row.sample_count / row.metadata.sample_rate_hz).toFixed(2)} s ·{' '}
                                {row.sample_count.toLocaleString()} samples
                              </small>
                            </td>
                            <td>{row.status}</td>
                            <td>
                              <div className="row-actions">
                                <Button
                                  size="sm"
                                  kind="ghost"
                                  disabled={row.status === 'recording' || !row.sample_count}
                                  onClick={() => setInspecting(row)}
                                >
                                  Visualize
                                </Button>
                                <Button
                                  size="sm"
                                  kind="ghost"
                                  renderIcon={Play}
                                  disabled={active || busy || !row.sample_count}
                                  onClick={() => {
                                    setSignal(null)
                                    setPrediction(null)
                                    setPage('Replay')
                                    void act(() =>
                                      window.myocontrol.request('start_replay', {
                                        recording_id: row.id,
                                      }),
                                    )
                                  }}
                                >
                                  Replay
                                </Button>
                                <Button
                                  size="sm"
                                  kind="ghost"
                                  disabled={busy || row.status === 'recording'}
                                  onClick={() =>
                                    void act(() => window.myocontrol.exportRecording(row.id))
                                  }
                                >
                                  Export
                                </Button>
                                <Button
                                  size="sm"
                                  kind="ghost"
                                  disabled={
                                    busy ||
                                    !sync.connected ||
                                    !['completed', 'stopped'].includes(row.status) ||
                                    !row.sample_count ||
                                    (!!row.operator_id && row.operator_id !== sync.operator_id)
                                  }
                                  onClick={() =>
                                    void act(() =>
                                      window.myocontrol.request('queue_upload', {
                                        recording_id: row.id,
                                      }),
                                    )
                                  }
                                >
                                  Sync
                                </Button>
                              </div>
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                  <Pagination
                    page={recordingPage}
                    pageSize={recordingPageSize}
                    pageSizes={[20, 50, 100]}
                    totalItems={shownRecordings.length}
                    onChange={({ page, pageSize }) => {
                      setRecordingPage(page)
                      setRecordingPageSize(pageSize)
                    }}
                  />
                  {!shownRecordings.length && (
                    <p className="empty">
                      {library.items.length
                        ? 'No recordings match these filters.'
                        : 'No recordings yet. Capture a signal or import a compatible four-channel recording.'}
                    </p>
                  )}
                </div>
              </>
            )}
          </>
        )}
        {page === 'Cloud sync' && (
          <div className="cloud-grid">
            <Tile>
              <h2>Operator account</h2>
              <p className="description">
                Cloud stores published recordings and research metadata. Capture and replay continue
                offline.
              </p>
              {identity.connected ? (
                <>
                  <p>{identity.display_name}</p>
                  <p className="description">{identity.base}</p>
                  <Button
                    kind="tertiary"
                    disabled={busy}
                    onClick={() => void act(() => window.myocontrol.logout())}
                  >
                    Sign out
                  </Button>
                </>
              ) : (
                <Form
                  onSubmit={(event) => {
                    event.preventDefault()
                    void act(async () => {
                      try {
                        await window.myocontrol.login({ base, email, password })
                      } finally {
                        setPassword('')
                      }
                    })
                  }}
                >
                  <TextInput
                    id="cloud-url"
                    labelText="Cloud URL"
                    value={base}
                    onChange={(event) => setBase(event.target.value)}
                    type="url"
                    required
                  />
                  <TextInput
                    id="email"
                    labelText="Email"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    type="email"
                    autoComplete="username"
                    required
                  />
                  <PasswordInput
                    id="password"
                    labelText="Password"
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    autoComplete="current-password"
                    required
                  />
                  <Button type="submit" disabled={busy || !status}>
                    Sign in
                  </Button>
                </Form>
              )}
            </Tile>
            <Tile>
              <div className="section-heading">
                <h2>Upload queue</h2>
                <Button
                  kind="ghost"
                  disabled={busy || !sync.connected}
                  onClick={() => void act(() => window.myocontrol.request('retry_sync'))}
                >
                  Retry pending
                </Button>
              </div>
              <p className="description">
                Select Sync on a recording to bind it to the signed-in operator. Uploads resume
                after reconnecting.
              </p>
              {sync.entries.length ? (
                sync.entries.map((entry) => (
                  <div className="sync-entry" key={entry.id}>
                    <Tag
                      type={
                        entry.state === 'synced'
                          ? 'green'
                          : entry.state === 'pending'
                            ? 'blue'
                            : 'red'
                      }
                    >
                      {entry.state}
                    </Tag>
                    <code>{entry.recording_id.slice(0, 8)}</code>
                    <span>{entry.attempts} attempts</span>
                    {entry.error && <p>{entry.error}</p>}
                  </div>
                ))
              ) : (
                <p className="empty">No uploads for this operator.</p>
              )}
              <h3 className="research-queue-heading">Research reports</h3>
              <p className="description">
                Experiments, model files and computed evaluations queued from the research details.
              </p>
              {sync.research_entries?.length ? (
                sync.research_entries.map((entry) => (
                  <div className="sync-entry" key={entry.id}>
                    <Tag
                      type={
                        entry.state === 'synced'
                          ? 'green'
                          : entry.state === 'pending' || entry.state === 'sending'
                            ? 'blue'
                            : 'red'
                      }
                    >
                      {entry.state}
                    </Tag>
                    <span>Research report</span>
                    <span>{entry.attempts} attempts</span>
                    {entry.error && <p role="alert">{entry.error}</p>}
                  </div>
                ))
              ) : (
                <p className="empty">No research reports queued.</p>
              )}
            </Tile>
          </div>
        )}
      </main>
      {inspecting && (
        <RecordingInspector
          recording={inspecting}
          onClose={() => setInspecting(null)}
          onChanged={refresh}
          disabled={active || busy}
        />
      )}
      {choosingModel && (
        <ModelPicker
          disabled={active || busy || !status}
          onClose={() => setChoosingModel(false)}
          onAction={act}
          onUseModel={(model) => {
            setChannels(model.channels)
            setRate(String(model.sample_rate_hz))
            setAcquisitionMode('recognition')
            if (page !== 'Personalisation' && page !== 'Replay') setPage('Acquisition')
          }}
        />
      )}
    </>
  )
}

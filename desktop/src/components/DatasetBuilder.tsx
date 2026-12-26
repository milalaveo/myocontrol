import { useState } from 'react'
import { Button, Form, Pagination, Select, SelectItem, TextInput, Tile } from '@carbon/react'
import { gestureName } from '../research'
import type { Recording } from '../types'

const classes = ['rest', 'fist', 'finger_spread', 'wrist_flexion', 'wrist_extension']
type Role = 'excluded' | 'calibration' | 'test'
type Props = {
  recordings: Recording[]
  disabled: boolean
  onCreate: (body: {
    name: string
    calibration_recording_ids: string[]
    test_recording_ids: string[]
  }) => Promise<void>
  onClose: () => void
}

export default function DatasetBuilder({ recordings, disabled, onCreate, onClose }: Props) {
  const [name, setName] = useState('')
  const [group, setGroup] = useState('')
  const [roles, setRoles] = useState<Record<string, Role>>({})
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const eligible = recordings.filter(
    (row) =>
      row.status === 'completed' &&
      classes.includes(row.gesture ?? '') &&
      [2, 4].includes(row.metadata.channel_map.length) &&
      row.metadata.sample_rate_hz === 1000 &&
      row.sample_count / row.metadata.sample_rate_hz >= 2 &&
      row.sample_count / row.metadata.sample_rate_hz <= 30,
  )
  const key = (row: Recording) => JSON.stringify([row.participant_key, row.metadata])
  const groups = Array.from(new Map(eligible.map((row) => [key(row), row])).entries())
  const current = groups.some(([id]) => id === group) ? group : groups[0]?.[0]
  const rows = eligible.filter((row) => key(row) === current)
  const sessionIds = Array.from(
    new Set(rows.flatMap((row) => (row.session_id ? [row.session_id] : []))),
  )
  const chosen = (role: Role) => rows.filter((row) => roles[row.id] === role)
  const selected = [...chosen('calibration'), ...chosen('test')]
  const sessionValid =
    ['calibration', 'test'].every(
      (role) => new Set(chosen(role as Role).map((row) => row.session_id ?? 'unknown')).size <= 1,
    ) && !(selected.some((row) => row.session_id) && selected.some((row) => !row.session_id))
  const matching = rows.filter((row) =>
    `${row.gesture} ${row.session_id ?? 'unregistered'} ${new Date(row.created_at).toLocaleString()}`
      .toLowerCase()
      .includes(search.trim().toLowerCase()),
  )
  const counts = (role: Role) =>
    classes
      .map(
        (code) =>
          `${gestureName(code)} ${chosen(role).filter((row) => row.gesture === code).length}`,
      )
      .join(' · ')
  const ready =
    name.trim().length > 0 &&
    sessionValid &&
    ['calibration', 'test'].every((role) =>
      classes.every((code) => rows.some((row) => row.gesture === code && roles[row.id] === role)),
    )
  return (
    <Tile className="dataset-builder" aria-label="Dataset builder">
      <div className="section-heading">
        <h2>Create dataset from saved recordings</h2>
        <Button kind="ghost" size="sm" onClick={onClose}>
          Close dataset builder
        </Button>
      </div>
      <p className="description">
        Assign separate whole repetitions to calibration and test. Test recordings stay fixed across
        every budget and never train the model.
      </p>
      {rows.length ? (
        <Form
          onSubmit={(event) => {
            event.preventDefault()
            void onCreate({
              name: name.trim(),
              calibration_recording_ids: chosen('calibration').map((row) => row.id),
              test_recording_ids: chosen('test').map((row) => row.id),
            })
          }}
        >
          <TextInput
            id="dataset-name"
            labelText="Dataset name"
            value={name}
            maxLength={160}
            required
            disabled={disabled}
            onChange={(event) => setName(event.target.value)}
          />
          <Select
            id="dataset-recording-group"
            labelText="Participant and signal configuration"
            value={current}
            disabled={disabled}
            onChange={(event) => {
              setGroup(event.target.value)
              setRoles({})
              setPage(1)
            }}
          >
            {groups.map(([id, row]) => (
              <SelectItem
                key={id}
                value={id}
                text={`${row.participant_key} · ${row.metadata.channel_map.length} channels · ${row.metadata.sample_rate_hz} Hz`}
              />
            ))}
          </Select>
          {!rows[0]?.session_id && (
            <p className="description">
              These recordings do not identify an electrode-placement session. Verify that they use
              the same participant and placement before assigning them to a dataset.
            </p>
          )}
          <div className="dataset-membership" role="status">
            <p>Calibration: {counts('calibration')}</p>
            <p>Test: {counts('test')}</p>
          </div>
          <p className="description">
            Use one capture session per role. Separate calibration and test sessions provide an
            independent-session evaluation. Do not mix registered sessions with recordings whose
            session is unknown.
          </p>
          {!sessionValid && (
            <p role="alert">Each role must use one session, with consistent session provenance.</p>
          )}
          <TextInput
            id="dataset-recording-search"
            labelText="Search eligible repetitions"
            value={search}
            onChange={(event) => {
              setSearch(event.target.value)
              setPage(1)
            }}
          />
          <div className="table-wrap dataset-selection">
            <table>
              <caption>Choose calibration and independent test repetitions</caption>
              <thead>
                <tr>
                  <th scope="col">Gesture</th>
                  <th scope="col">Recorded</th>
                  <th scope="col">Duration</th>
                  <th scope="col">Session</th>
                  <th scope="col">Use as</th>
                </tr>
              </thead>
              <tbody>
                {matching.slice((page - 1) * pageSize, page * pageSize).map((row) => (
                  <tr key={row.id}>
                    <td>{gestureName(row.gesture ?? '')}</td>
                    <td>{new Date(row.created_at).toLocaleString()}</td>
                    <td>{(row.sample_count / row.metadata.sample_rate_hz).toFixed(1)} s</td>
                    <td>
                      {row.session_id ? (
                        <span title={row.session_id}>
                          Session {sessionIds.indexOf(row.session_id) + 1} ·{' '}
                          {new Date(row.created_at).toLocaleString()}
                        </span>
                      ) : (
                        'Unregistered session'
                      )}
                    </td>
                    <td>
                      <Select
                        id={`recording-role-${row.id}`}
                        labelText={`Role for ${gestureName(row.gesture ?? '')} recording ${row.id}`}
                        hideLabel
                        value={roles[row.id] ?? 'excluded'}
                        disabled={disabled}
                        onChange={(event) =>
                          setRoles((currentRoles) => ({
                            ...currentRoles,
                            [row.id]: event.target.value as Role,
                          }))
                        }
                      >
                        <SelectItem value="excluded" text="Exclude" />
                        <SelectItem value="calibration" text="Calibration" />
                        <SelectItem value="test" text="Test" />
                      </Select>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <Pagination
              page={page}
              pageSize={pageSize}
              pageSizes={[20, 50, 100]}
              totalItems={matching.length}
              onChange={({ page: nextPage, pageSize: nextSize }) => {
                setPage(nextPage)
                setPageSize(nextSize)
              }}
            />
          </div>
          <p className="description">
            Include every gesture in both roles. One repetition per gesture supports budget 1; add
            two or three for larger calibration budgets. Choose a compatible source package in the
            next step to adapt LDA, SVM or MLP.
          </p>
          <Button size="sm" type="submit" disabled={disabled || !ready}>
            Save frozen dataset
          </Button>
        </Form>
      ) : (
        <p className="empty">
          No compatible labelled recordings yet. Collect rest, fist, finger-spread, wrist-flexion
          and wrist-extension repetitions under Personalisation, or prepare the demo dataset.
        </p>
      )}
    </Tile>
  )
}

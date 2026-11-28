import assert from 'node:assert/strict'
import test from 'node:test'
import { isTargetDataset } from '../src/research.ts'

test('imported model provenance without recording IDs is not a target dataset and stays unchanged', () => {
  const imported = Object.freeze({
    id: 'imported-db2',
    name: 'DB2 imported provenance',
    source_kind: 'imported',
    classes: ['rest', 'fist', 'finger_spread'],
    members: [],
    training_provenance: 'unknown',
  })
  assert.equal(isTargetDataset(imported), false)
  assert.equal('recording_ids' in imported, false)
})

test('complete calibration/test snapshots remain selectable; incomplete role coverage does not', () => {
  const target = {
    id: 'target',
    name: 'Saved target split',
    source_kind: 'synthetic',
    participant_key: 'p-01',
    channels: 2,
    sample_rate_hz: 1000,
    classes: ['rest', 'fist'],
    recording_ids: ['cal-rest', 'cal-fist', 'test-rest', 'test-fist'],
    calibration_repetitions: { rest: 1, fist: 1 },
    test_repetitions: 1,
    members: [{ role: 'calibration' }, { role: 'test' }],
  }
  assert.equal(isTargetDataset(target), true)
  assert.equal(isTargetDataset({ ...target, calibration_repetitions: undefined }), false)
  assert.equal(isTargetDataset({ ...target, calibration_repetitions: { rest: 1 } }), false)
  assert.equal(isTargetDataset({ ...target, members: [{ role: 'source_train' }] }), false)
})

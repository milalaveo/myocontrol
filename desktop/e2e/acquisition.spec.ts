import { seedResearch } from './seed'
import { test, expect, _electron as electron } from '@playwright/test'
import fs from 'node:fs/promises'
import { execFileSync } from 'node:child_process'
import os from 'node:os'
import path from 'node:path'

// Seed recoverable capture outcomes through the real Store, without opening a radio.
test('unsaved capture drafts survive restart and require explicit save or discard', async () => {
  test.setTimeout(90000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-drafts-e2e-'))
  const runtimeRoot = path.resolve('../local-runtime')
  const python =
    process.env.MYOCONTROL_PYTHON ||
    path.join(
      runtimeRoot,
      '.venv',
      process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python',
    )
  execFileSync(
    python,
    [
      '-c',
      `
import sys
from pathlib import Path
from myocontrol_runtime.storage.store import Store
store = Store(Path(sys.argv[1]) / 'local')
meta = {'sample_rate_hz':1000, 'channel_map':[0,1,2,3], 'source_kind':'synthetic', 'source_name':'Draft recovery fixture', 'units':'ADC counts'}
for participant in ['save-me','discard-me','recover-me']:
    identifier = store.create(meta, participant, draft=True)
    store.append(identifier, 0, [[512,513,510,509],[514,511,513,508]]*1000)
    if participant != 'recover-me':
        store.finish(identifier, 'stopped', 'Operator stopped fixture')
`,
      profile,
    ],
    { env: { ...process.env, PYTHONPATH: runtimeRoot }, windowsHide: true },
  )
  const env = Object.fromEntries(
    Object.entries(process.env).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  )
  delete env.ELECTRON_RUN_AS_NODE
  env.MYOCONTROL_PROFILE = profile
  env.MYOCONTROL_E2E = '1'
  const launch = () =>
    electron.launch(
      process.env.MYOCONTROL_TEST_EXECUTABLE
        ? {
            executablePath: process.env.MYOCONTROL_TEST_EXECUTABLE,
            args: [`--user-data-dir=${profile}`],
            env,
          }
        : { args: ['.'], env },
    )
  let application = await launch()
  try {
    let page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    const drafts = await page.evaluate(() =>
      window.myocontrol.request<{ items: import('../src/types').Recording[] }>(
        'list_recording_drafts',
      ),
    )
    expect(drafts.items).toHaveLength(3)
    expect(drafts.items.find((row) => row.participant_key === 'recover-me')?.status).toBe(
      'interrupted',
    )
    expect(
      await page.evaluate(
        async () =>
          (await window.myocontrol.request<import('../src/types').Library>('recordings')).items,
      ),
    ).toEqual([])
    const review = page.getByLabel('Recording draft review', { exact: true })
    await page
      .getByLabel('Unsaved recordings', { exact: true })
      .selectOption(drafts.items.find((row) => row.participant_key === 'save-me')!.id)
    await expect(review).toContainText('save-me')
    await review.getByLabel('Recording name', { exact: true }).fill('My saved capture')
    await review.getByRole('button', { name: 'Save recording', exact: true }).click()
    await page
      .getByLabel('Unsaved recordings', { exact: true })
      .selectOption(drafts.items.find((row) => row.participant_key === 'discard-me')!.id)
    await review.getByRole('button', { name: 'Discard', exact: true }).click()
    await review.getByRole('button', { name: 'Keep reviewing', exact: true }).click()
    expect(
      (
        await page.evaluate(() =>
          window.myocontrol.request<{ items: unknown[] }>('list_recording_drafts'),
        )
      ).items,
    ).toHaveLength(2)
    await review.getByRole('button', { name: 'Discard', exact: true }).click()
    await review.getByRole('button', { name: 'Discard recording', exact: true }).click()
    await expect(review).toContainText('recover-me')
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    await expect(page.getByRole('caption')).toHaveText('Local recordings (1)')
    await expect(page.getByRole('cell', { name: 'My saved capture', exact: false })).toBeVisible()
    await application.close()
    application = await launch()
    page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await expect(page.getByLabel('Recording draft review', { exact: true })).toContainText(
      'recover-me',
    )
    const restored = await page.evaluate(() =>
      window.myocontrol.request<{ items: import('../src/types').Recording[] }>(
        'list_recording_drafts',
      ),
    )
    expect(restored.items.map((row) => row.participant_key)).toEqual(['recover-me'])
    await page.getByRole('tab', { name: 'Live recognition', exact: true }).click()
    await expect(
      page.getByRole('button', { name: 'Start recognition', exact: true }),
    ).toBeDisabled()
    await expect(page.getByRole('button', { name: 'Choose model', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Start recording', exact: true })).toHaveCount(0)
    if (process.env.MYOCONTROL_E2E_SCREENSHOTS === '1')
      await page.screenshot({ path: 'test-results/acquisition-draft.png', fullPage: true })
  } finally {
    await application.close()
  }
})

test('personalisation identifies source and target and saves a distinct evaluated model', async () => {
  test.setTimeout(90000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-personalisation-e2e-'))
  const env = Object.fromEntries(
    Object.entries(process.env).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  )
  delete env.ELECTRON_RUN_AS_NODE
  env.MYOCONTROL_PROFILE = profile
  env.MYOCONTROL_E2E = '1'
  seedResearch(profile)
  const application = await electron.launch(
    process.env.MYOCONTROL_TEST_EXECUTABLE
      ? {
          executablePath: process.env.MYOCONTROL_TEST_EXECUTABLE,
          args: [`--user-data-dir=${profile}`],
          env,
        }
      : { args: ['.'], env },
  )
  try {
    const page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()

    await page.getByRole('button', { name: 'Train a model', exact: true }).click()
    await expect(page.getByLabel('Personalisation workspace', { exact: true })).toBeVisible()
    await expect(page.getByText('No compatible source model', { exact: true })).toBeAttached()
    await page.getByLabel('Calibration data', { exact: true }).selectOption('saved')
    const library = await page.evaluate(() =>
      window.myocontrol.request<import('../src/research').ResearchLibrary>('research_library'),
    )
    const dataset = library.datasets.find((row) => row.participant_key === 'demo-target-01')!
    await page.getByLabel('Saved dataset', { exact: true }).selectOption(dataset.id)
    const source = library.models.find((row) => row.family === 'lda' && row.source_model_eligible)!
    await page.getByLabel('Source model', { exact: true }).selectOption(source.id)
    await page.getByLabel('Calibration repetitions per gesture', { exact: true }).selectOption('2')
    await page
      .getByLabel('Experiment name (optional)', { exact: true })
      .fill('Personalisation UI check')
    await page.getByRole('button', { name: 'Run personalisation', exact: true }).click()
    await expect(
      page.getByRole('heading', { name: 'Personalisation UI check', exact: true }),
    ).toBeVisible()
    const after = await page.evaluate(() =>
      window.myocontrol.request<import('../src/research').ResearchLibrary>('research_library'),
    )
    const run = after.runs.find((row) => row.name === 'Personalisation UI check')!
    expect(run.target_participant_key).toBe('demo-target-01')
    expect(run.condition).toBe('personalised')
    expect(run.budget).toBe(2)
    expect(after.models.find((row) => row.id === run.model_id)?.parent_model_id).toBe(source.id)
    expect(after.models.find((row) => row.id === source.id)?.sha256).toBe(source.sha256)
    expect(
      after.results.find((row) => row.id === run.result_id)?.metrics.test_windows,
    ).toBeGreaterThan(0)
    if (process.env.MYOCONTROL_E2E_SCREENSHOTS === '1')
      await page.screenshot({ path: 'test-results/personalisation.png', fullPage: true })
    await page.getByRole('button', { name: 'Use in live recognition', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Control', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Start recognition', exact: true })).toBeVisible()
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
      .toBeLessThanOrEqual(0)
    if (process.env.MYOCONTROL_E2E_SCREENSHOTS === '1')
      await page.screenshot({ path: 'test-results/live-recognition.png', fullPage: true })
    await page.setViewportSize({ width: 1800, height: 900 })
    const waveform = page.getByRole('img', { name: '4-channel signal waveform', exact: true })
    await expect
      .poll(() =>
        waveform.evaluate((element) =>
          Math.abs(
            element.clientWidth - (element.querySelector<HTMLElement>('.uplot')?.clientWidth ?? 0),
          ),
        ),
      )
      .toBeLessThanOrEqual(1)
    // uPlot consumes ResizeObserver delivery after the viewport has changed.
    // Assert the settled layout rather than the previous frame's canvas size.
    await page.setViewportSize({ width: 900, height: 800 })
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
      .toBeLessThanOrEqual(0)
    if (process.env.MYOCONTROL_E2E_SCREENSHOTS === '1')
      await page.screenshot({ path: 'test-results/live-recognition-narrow.png', fullPage: true })
    await page.setViewportSize({ width: 1366, height: 900 })
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    const recordingRow = page.getByRole('row').filter({ hasText: 'demo-target-01' }).first()
    await recordingRow.getByRole('button', { name: 'Replay', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Replay', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Pause', exact: true }).click()
    await page.getByText('Gesture preview', { exact: true }).click()
    await expect(page.getByRole('switch', { name: /Gesture preview/ })).toBeChecked()
    await expect(page.getByLabel('Bluetooth serial port or manual address')).toHaveCount(0)
    await expect(
      page.getByRole('heading', { name: 'Recognized gesture', exact: true }),
    ).toBeVisible()
    if (process.env.MYOCONTROL_E2E_SCREENSHOTS === '1')
      await page.screenshot({ path: 'test-results/replay-hand.png', fullPage: true })
    await page.getByRole('button', { name: 'Stop replay', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Replay again', exact: true })).toBeEnabled()
    await page.getByRole('button', { name: 'Train a model', exact: true }).click()
    await expect(
      page.getByRole('button', { name: 'Start guided recording', exact: true }),
    ).toBeVisible()
    const previewRecording = await page.evaluate(async () =>
      (await window.myocontrol.request<import('../src/types').Library>('recordings')).items.find(
        (row) => row.participant_key === 'demo-target-01',
      )!,
    )
    // A controlled UI-event boundary; acceptance/retry membership is exercised with a simulated SDK in Python.
    await application.evaluate(({ BrowserWindow }, row) => {
      BrowserWindow.getAllWindows()[0].webContents.send('runtime:event', {
        event: 'calibration',
        data: {
          id: '00000000-0000-4000-8000-000000000099',
          participant_key: row.participant_key,
          status: 'running',
          phase: 'review',
          gesture: row.gesture,
          role: 'calibration',
          repetition: 1,
          step: 1,
          total_steps: 9,
          remaining_seconds: 0,
          recording_ids: [row.id],
          attempt_recording_ids: [row.id],
          calibration_recording_ids: [],
          test_recording_ids: [],
          rejected_recording_ids: [],
          message: 'Review this repetition',
          review_recording_id: row.id,
          review_can_accept: true,
          attempt: 1,
        },
      })
    }, previewRecording)
    const repetitionReview = page.getByLabel('Review current repetition', { exact: true })
    await expect(repetitionReview).toBeVisible()
    await expect(
      repetitionReview.getByRole('button', { name: 'Accept recording', exact: true }),
    ).toBeEnabled()
    await expect(
      repetitionReview.getByRole('button', { name: 'Record again', exact: true }),
    ).toBeEnabled()
  } finally {
    await application.close()
  }
})

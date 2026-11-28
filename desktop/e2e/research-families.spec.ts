import { test, expect, _electron as electron } from '@playwright/test'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import type { ResearchLibrary } from '../src/research'
import type { Library } from '../src/types'

test('all families run in a bounded batch and a saved model is evaluated without fitting', async () => {
  test.setTimeout(180000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-families-e2e-'))
  const env = Object.fromEntries(
    Object.entries({ ...process.env, MYOCONTROL_PROFILE: profile, MYOCONTROL_E2E: '1' }).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  )
  delete env.ELECTRON_RUN_AS_NODE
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
    await page.getByRole('button', { name: 'Experiments', exact: true }).click()
    await page.getByRole('button', { name: 'Prepare demo dataset', exact: true }).click()
    // Preparation persists real signals; completion is the button becoming usable
    // after its own and the parent library refresh, not the end of the click event.
    await expect(
      page.getByRole('button', { name: 'Prepare demo dataset', exact: true }),
    ).toBeEnabled({ timeout: 30000 })
    await expect(page.locator('.cds--inline-notification--error')).toHaveCount(0)
    await expect(page.getByLabel('Model family', { exact: true })).toBeVisible()
    await page.getByLabel('Experiment name (optional)').fill('Family batch')
    await page.locator('label[for="research-batch"]').click()
    await page.locator('label[for="batch-svm"]').click()
    await page.locator('label[for="batch-mlp"]').click()
    await page.locator('label[for="batch-budget-2"]').click()
    await page.locator('label[for="batch-budget-3"]').click()
    await page.getByRole('button', { name: 'Run batch', exact: true }).click()
    await expect(page.getByLabel('Evaluation metrics', { exact: true })).toBeVisible({
      timeout: 90000,
    })
    const library = await page.evaluate(() =>
      window.myocontrol.request<ResearchLibrary>('research_library'),
    )
    const fitted = library.runs.filter(
      (run) => run.name.startsWith('Family batch') && run.kind !== 'evaluate',
    )
    expect(new Set(fitted.map((run) => run.family))).toEqual(new Set(['lda', 'svm', 'mlp']))
    expect(fitted.every((run) => run.status === 'succeeded' && run.budget === 1)).toBe(true)
    expect(
      new Set(
        library.models.filter((model) => model.source_model_eligible).map((model) => model.family),
      ),
    ).toEqual(new Set(['lda', 'svm', 'mlp']))
    const target = library.models.find(
      (model) => model.family === 'svm' && model.name.startsWith('Family batch'),
    )!
    await page.getByRole('button', { name: 'New experiment', exact: true }).click()
    await page.getByLabel('Operation', { exact: true }).selectOption('evaluate')
    await page.getByLabel('Saved model', { exact: true }).selectOption(target.id)
    await page.getByLabel('Experiment name (optional)').fill('Fixed SVM check')
    await page.getByRole('button', { name: 'Evaluate model', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'Fixed SVM check', exact: true })).toBeVisible()
    const evaluated = await page.evaluate(() =>
      window.myocontrol.request<ResearchLibrary>('research_library'),
    )
    expect(evaluated.models.map((model) => model.sha256).sort()).toEqual(
      library.models.map((model) => model.sha256).sort(),
    )
    expect(evaluated.runs.find((run) => run.name === 'Fixed SVM check')).toMatchObject({
      budget: 0,
      kind: 'evaluate',
      model_id: target.id,
      status: 'succeeded',
    })
    expect(
      evaluated.results.find(
        (result) =>
          result.run_id === evaluated.runs.find((run) => run.name === 'Fixed SVM check')?.id,
      )?.metrics.test_windows,
    ).toBeGreaterThan(0)

    const packagePath = path.join(profile, 'source-package.json')
    await application.evaluate(({ dialog }, filePath) => {
      dialog.showSaveDialog = async () => ({ canceled: false, filePath })
    }, packagePath)
    await page.getByRole('button', { name: 'Models', exact: true }).click()
    const source = evaluated.models.find(
      (model) =>
        model.family === 'svm' && model.condition === 'source_only' && model.source_model_eligible,
    )!
    const sourceRow = page
      .getByRole('row')
      .filter({ has: page.getByRole('cell', { name: source.name, exact: false }) })
      .filter({ hasText: 'SVM' })
      .first()
    await sourceRow.getByRole('button', { name: 'Export source package', exact: true }).click()
    await expect
      .poll(async () =>
        fs
          .readFile(packagePath, 'utf8')
          .then((body) => JSON.parse(body).format)
          .catch(() => null),
      )
      .toBe('myocontrol-source-package-v1')
    await application.evaluate(({ dialog }, filePath) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [filePath] })
    }, packagePath)
    await page.getByRole('button', { name: 'Import model package', exact: true }).click()
    await expect(
      page.getByRole('button', { name: 'Import model package', exact: true }),
    ).toBeEnabled()
    await expect
      .poll(async () =>
        (await page.getByRole('alert').allTextContents()).filter((text) => text.trim()),
      )
      .toEqual([])
    const modelPath = path.join(profile, 'target-model.json')
    await application.evaluate(({ dialog }, filePath) => {
      dialog.showSaveDialog = async () => ({ canceled: false, filePath })
    }, modelPath)
    await page
      .getByRole('row')
      .filter({ hasText: target.name })
      .getByRole('button', { name: 'Export model JSON', exact: true })
      .click()
    await expect
      .poll(async () =>
        fs
          .readFile(modelPath, 'utf8')
          .then((body) => JSON.parse(body).family)
          .catch(() => null),
      )
      .toBe('svm')
  } finally {
    await application.close()
  }
})

test('continuous labels create derived repetitions with original sample coordinates', async () => {
  test.setTimeout(90000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-segments-e2e-'))
  const signalPath = path.join(profile, 'continuous.json')
  await fs.writeFile(
    signalPath,
    JSON.stringify({
      format: 'myocontrol-signal-v1',
      sample_rate_hz: 1000,
      channel_map: [0, 1],
      source_kind: 'synthetic',
      source_name: 'Continuous labels fixture',
      source_version: '1',
      units: 'arbitrary',
      status: 'completed',
      purpose: 'research',
      session_id: '6702ac0c-97c3-45e4-a326-9c4f00000001',
      samples: Array.from({ length: 9000 }, (_, index) => [
        Math.sin(index / 13),
        Math.cos(index / 17),
      ]),
      segments: ['rest', 'fist', 'finger_spread'].map((gesture, index) => ({
        gesture,
        start_sample: index * 3000,
        end_sample: (index + 1) * 3000,
        repetition: 1,
      })),
    }),
  )
  const env = Object.fromEntries(
    Object.entries({ ...process.env, MYOCONTROL_PROFILE: profile, MYOCONTROL_E2E: '1' }).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  )
  delete env.ELECTRON_RUN_AS_NODE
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
    await application.context().tracing.start({ screenshots: true, snapshots: true })
    const page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await application.evaluate(({ dialog }, filePath) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [filePath] })
    }, signalPath)
    const original = await page.evaluate(() =>
      window.myocontrol.importRecording('continuous-participant'),
    )
    expect(original).not.toBeNull()
    await page.setViewportSize({ width: 900, height: 680 })
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    await page.getByRole('button', { name: 'Visualize', exact: true }).click()
    const splitButton = page
      .getByRole('dialog', { name: 'Recording visualization', exact: true })
      .getByRole('button', { name: 'Create labelled repetitions', exact: true })
    await expect(splitButton).toBeEnabled()
    // Carbon scrolls the modal when focus changes. Let that finish before the
    // pointer press so the button cannot move between mouse-down and mouse-up.
    await splitButton.focus()
    await expect(splitButton).toBeFocused()
    await splitButton.click()
    await expect(
      page.getByText('3 labelled repetitions saved in Recordings.', { exact: false }),
    ).toBeVisible()
    const library = await page.evaluate(() => window.myocontrol.request<Library>('recordings'))
    const derived = library.items.filter((row) => row.id !== original!.id)
    expect(derived).toHaveLength(3)
    expect(
      derived.every(
        (row) =>
          row.sample_count === 3000 &&
          row.status === 'completed' &&
          row.participant_key === 'continuous-participant',
      ),
    ).toBe(true)
    for (const [gesture, start] of [
      ['rest', 0],
      ['fist', 3000],
      ['finger_spread', 6000],
    ] as const) {
      const recording = derived.find((row) => row.gesture === gesture)!
      const annotation = await page.evaluate(
        (id) => window.myocontrol.request('research_detail', { collection: 'annotations', id }),
        recording.id,
      )
      expect(annotation).toMatchObject({
        original_recording_id: original!.id,
        original_sha256: original!.sha256,
        original_start_sample: start,
        original_end_sample: start + 3000,
      })
    }
    const secondPath = path.join(profile, 'second-session.json')
    const second = JSON.parse(await fs.readFile(signalPath, 'utf8'))
    second.session_id = '6702ac0c-97c3-45e4-a326-9c4f00000002'
    second.samples = second.samples.map((sample: number[]) =>
      sample.map((value) => value * 1.1 + 0.02),
    )
    await fs.writeFile(secondPath, JSON.stringify(second))
    await application.evaluate(({ dialog }, filePath) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [filePath] })
    }, secondPath)
    const nextRecording = await page.evaluate(() =>
      window.myocontrol.importRecording('continuous-participant'),
    )
    await page.evaluate(
      (recording_id) => window.myocontrol.request('split_recording', { recording_id }),
      nextRecording!.id,
    )
    await page.getByRole('button', { name: 'Close', exact: true }).click()
    await page.getByRole('button', { name: 'Experiments', exact: true }).click()
    await page.getByRole('button', { name: 'Choose saved recordings', exact: true }).click()
    const builder = page.getByLabel('Dataset builder', { exact: true })
    await builder.getByLabel('Dataset name', { exact: true }).fill('Separate capture sessions')
    for (const gesture of ['rest', 'fist', 'finger spread']) {
      const rows = builder.getByRole('row', { name: new RegExp(`^${gesture} `) })
      await expect(rows).toHaveCount(2)
      await rows.first().getByRole('combobox').selectOption('calibration')
      await rows.last().getByRole('combobox').selectOption('test')
    }
    await builder.getByRole('button', { name: 'Save frozen dataset', exact: true }).click()
    await expect(page.getByLabel('Saved dataset', { exact: true })).toContainText(
      'Separate capture sessions',
    )
    const research = await page.evaluate(() =>
      window.myocontrol.request<ResearchLibrary>('research_library'),
    )
    expect(
      research.datasets.find((dataset) => dataset.name === 'Separate capture sessions')
        ?.validation_scope,
    ).toBe('independent_session')
  } finally {
    try {
      await application
        .context()
        .tracing.stop(
          test.info().status !== test.info().expectedStatus
            ? { path: test.info().outputPath('electron-trace.zip') }
            : undefined,
        )
    } finally {
      await application.close()
    }
  }
})

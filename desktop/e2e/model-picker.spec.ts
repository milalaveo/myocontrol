import { expect, test, _electron as electron } from '@playwright/test'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'

test('ready-made and saved models work without importing files or creating demo recordings', async () => {
  test.setTimeout(90000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-model-picker-'))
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
    const catalog = await page.evaluate(() =>
      window.myocontrol.request<{ items: { id: string; name: string; family: string }[] }>(
        'list_pretrained_models',
      ),
    )
    expect(catalog.items.map((item) => item.id)).toEqual(
      expect.arrayContaining(['db2-td-lda-4ch', 'db2-linear-svm-4ch', 'db2-mlp-4ch']),
    )
    await page.getByRole('tab', { name: 'Live recognition', exact: true }).click()
    for (const family of ['td-lda', 'linear-svm', 'mlp']) {
      await page.getByRole('button', { name: 'Choose model', exact: true }).click()
      const picker = page.getByRole('dialog')
      await expect(picker.getByRole('tab', { name: 'Ready-made', exact: true })).toBeVisible()
      await picker.getByLabel('Ready-made model', { exact: true }).selectOption(`db2-${family}-4ch`)
      await expect(picker).toContainText('NinaPro DB2')
      await picker.getByRole('button', { name: 'Use selected model', exact: true }).click()
      await expect(picker).not.toBeVisible()
      await expect(page.getByLabel('Channels', { exact: true })).toHaveCount(0)
      const state = await page.evaluate(() =>
        window.myocontrol.request<import('../src/types').Status>('status'),
      )
      expect(state.model?.name).toBe(
        catalog.items.find((model) => model.id === `db2-${family}-4ch`)!.name,
      )
      expect(state.model?.classes).toEqual([
        'rest',
        'fist',
        'finger_spread',
        'wrist_flexion',
        'wrist_extension',
      ])
      const recordings = await page.evaluate(() =>
        window.myocontrol.request<{ items: unknown[] }>('recordings'),
      )
      expect(recordings.items).toEqual([])
    }
    await page.getByRole('button', { name: 'Choose model', exact: true }).click()
    const picker = page.getByRole('dialog')
    await picker.getByRole('tab', { name: 'Saved models', exact: true }).click()
    const library = await page.evaluate(() =>
      window.myocontrol.request<import('../src/research').ResearchLibrary>('research_library'),
    )
    const svm = library.models.find((model) => model.family === 'svm')!
    await picker.getByLabel('Saved model', { exact: true }).selectOption(svm.id)
    await picker.getByRole('button', { name: 'Use selected model', exact: true }).click()
    await expect(picker).not.toBeVisible()
    await page.getByRole('button', { name: 'Models', exact: true }).click()
    await page.getByRole('button', { name: 'Choose a model', exact: true }).click()
    await picker.getByRole('tab', { name: 'Import a file', exact: true }).click()
    await expect(
      picker.getByRole('heading', { name: 'Import a MyoControl model JSON' }),
    ).toBeVisible()
    await expect(picker).toContainText('Signal recordings are imported under Recordings')
    const importedPath = path.join(profile, 'imported-svm-model.json')
    // Use native exporter bytes: rewriting hashed numerical pools through JS changes number encoding.
    const nativeModel = await fs.readFile(
      path.join(profile, 'local', 'models', `research-${svm.id}.json`),
      'utf8',
    )
    await fs.writeFile(importedPath, nativeModel.replace('{', '{"import_fixture":"external",'))
    await application.evaluate(({ dialog }, filePath) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [filePath] })
    }, importedPath)
    await picker.getByRole('button', { name: 'Choose model JSON…', exact: true }).click()
    await expect(picker).not.toBeVisible()

    const db2 = catalog.items.find((model) => model.id === 'local-db2-lda')
    if (db2) {
      await page.getByRole('button', { name: 'Models', exact: true }).click()
      await page.getByRole('button', { name: 'Choose a model', exact: true }).click()
      await picker.getByLabel('Ready-made model', { exact: true }).selectOption(db2.id)
      await expect(picker).toContainText('DB2')
      await picker.getByRole('button', { name: 'Use selected model', exact: true }).click()
      await expect(picker).not.toBeVisible()
      await expect(page.getByLabel('Channels', { exact: true })).toHaveCount(0)
    }
    const selected = await page.evaluate(() =>
      window.myocontrol.request<import('../src/types').Status>('status'),
    )
    await application.close()
    application = await launch()
    page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    const restored = await page.evaluate(() =>
      window.myocontrol.request<import('../src/types').Status>('status'),
    )
    expect(restored.model).toEqual(selected.model)
    await page.getByRole('button', { name: 'Models', exact: true }).click()
    await expect(page.getByRole('caption')).toHaveText('Saved models')
    await page.getByRole('button', { name: 'Experiments', exact: true }).click()
    await expect(page.getByRole('button', { name: 'New experiment', exact: true })).toBeDisabled()
    await expect(page.getByText('Workspace could not be displayed')).toHaveCount(0)
  } finally {
    await application.close()
  }
})

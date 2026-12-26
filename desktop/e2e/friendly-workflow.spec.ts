import { test, expect, _electron as electron } from '@playwright/test'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { seedResearch } from './seed'

test('target-only needs no source and its saved model opens in live recognition', async () => {
  test.setTimeout(90000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-friendly-'))
  seedResearch(profile)
  const env = Object.fromEntries(
    Object.entries(process.env).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  )
  delete env.ELECTRON_RUN_AS_NODE
  env.MYOCONTROL_PROFILE = profile
  env.MYOCONTROL_E2E = '1'
  const app = await electron.launch(
    process.env.MYOCONTROL_TEST_EXECUTABLE
      ? {
          executablePath: process.env.MYOCONTROL_TEST_EXECUTABLE,
          args: [`--user-data-dir=${profile}`],
          env,
        }
      : { args: ['.'], env },
  )
  try {
    const page = await app.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Help with model choices', exact: true }).focus()
    await expect(page.getByRole('tooltip')).toContainText('Target-only')
    await page.keyboard.press('Escape')
    await page.getByRole('button', { name: /MY RECORDINGS ONLY/ }).click()
    await expect(
      page.getByRole('heading', { name: 'Train on my recordings', exact: true }),
    ).toBeVisible()
    await expect(page.getByLabel('Source model', { exact: true })).toHaveCount(0)
    await page.getByLabel('Calibration data', { exact: true }).selectOption('saved')
    const before = await page.evaluate(() =>
      window.myocontrol.request<import('../src/research').ResearchLibrary>('research_library'),
    )
    const dataset = before.datasets.find((row) => row.participant_key === 'demo-target-01')!
    await page.getByLabel('Saved dataset', { exact: true }).selectOption(dataset.id)
    await page.getByLabel('Calibration repetitions per gesture', { exact: true }).selectOption('2')
    await page.getByLabel('Experiment name (optional)', { exact: true }).fill('My own model')
    await page.getByRole('button', { name: 'Train and save model', exact: true }).click()
    await expect(page.getByRole('heading', { name: 'My own model', exact: true })).toBeVisible()
    const after = await page.evaluate(() =>
      window.myocontrol.request<import('../src/research').ResearchLibrary>('research_library'),
    )
    const run = after.runs.find((row) => row.name === 'My own model')!
    expect(run.condition).toBe('target_only')
    const model = after.models.find((row) => row.id === run.model_id)!
    expect(model.parent_model_id).toBeFalsy()
    expect(
      after.results.find((row) => row.id === run.result_id)?.metrics.test_windows,
    ).toBeGreaterThan(0)
    expect(
      after.models.filter((row) => row.source_model_eligible).map((row) => row.sha256),
    ).toEqual(before.models.filter((row) => row.source_model_eligible).map((row) => row.sha256))
    await page.getByRole('button', { name: 'Use in live recognition', exact: true }).click()
    await expect(page.getByText('USING: Trained on your recordings', { exact: true })).toBeVisible()
    await expect(page.getByText('No live prediction', { exact: true })).toBeVisible()
    await expect(page.getByLabel('Separate rest reference', { exact: true })).toHaveCount(0)
    await expect(
      page.getByRole('img', { name: '4-channel signal waveform', exact: true }),
    ).toBeVisible()
    await page.setViewportSize({ width: 1440, height: 1000 })
    const monitor = await page.locator('.acquisition-monitor').boundingBox()
    const hand = await page.locator('.acquisition-recognition').boundingBox()
    expect(Math.abs(monitor!.y - hand!.y)).toBeLessThan(2)
    await page.screenshot({ path: 'test-results/friendly-live.png', fullPage: true })
    await page.setViewportSize({ width: 900, height: 800 })
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth))
      .toBeLessThanOrEqual(0)
    await page.getByRole('button', { name: 'Choose model', exact: true }).click()
    await page.getByRole('tab', { name: 'Saved models', exact: true }).click()
    await expect(
      page
        .getByLabel('Saved model', { exact: true })
        .locator('option', { hasText: 'My own model' }),
    ).toContainText('My recordings')
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    // Controlled event boundary: a stalled stream must not leave the last gesture active.
    const idle = await page.evaluate(() =>
      window.myocontrol.request<import('../src/types').Status>('status'),
    )
    await app.evaluate(({ BrowserWindow }, status) => {
      const contents = BrowserWindow.getAllWindows()[0].webContents
      contents.send('runtime:event', {
        event: 'status',
        data: { ...status, state: 'running', mode: 'live' },
      })
      contents.send('runtime:event', {
        event: 'prediction',
        data: { gesture: 'fist', processing_ms: 0.1 },
      })
    }, idle)
    await expect(page.locator('.acquisition-recognition__gesture')).toHaveText('fist')
    await expect(page.locator('.acquisition-recognition__gesture')).toHaveText(
      'Waiting for fresh data',
    )
  } finally {
    await app.close()
  }
})

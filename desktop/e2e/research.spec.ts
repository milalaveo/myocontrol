import { seedResearch } from './seed'
import { test, expect, _electron as electron } from '@playwright/test'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'

test('labelled demo runs without a device, preserves evaluated models and opens real labels', async () => {
  test.setTimeout(90000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-research-e2e-'))
  const env: Record<string, string> = {
    ...Object.fromEntries(
      Object.entries(process.env).filter(
        (entry): entry is [string, string] => entry[1] !== undefined,
      ),
    ),
    MYOCONTROL_PROFILE: profile,
    MYOCONTROL_E2E: '1',
  }
  delete env.ELECTRON_RUN_AS_NODE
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
  seedResearch(profile)
  let application = await launch()
  try {
    let page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Experiments', exact: true }).click()
    await page.getByRole('button', { name: 'New experiment', exact: true }).click()
    await expect(page.getByLabel('Saved dataset', { exact: true })).toBeVisible()
    await page.getByLabel('Experiment name (optional)').fill('Offline target-only pilot')
    await page.getByLabel('Calibration repetitions per gesture', { exact: true }).selectOption('1')
    await page.getByRole('button', { name: 'Run experiment', exact: true }).click()
    await expect(page.getByLabel('Evaluation metrics', { exact: true })).toBeVisible()
    await expect(page.getByLabel('Research details')).toContainText('Synthetic demo')
    const saved = await page.evaluate(async () =>
      window.myocontrol.request<import('../src/research').ResearchLibrary>('research_library'),
    )
    const run = saved.runs.find((item) => item.name === 'Offline target-only pilot')
    expect(run?.status).toBe('succeeded')
    expect(run?.budget).toBe(1)
    expect(
      saved.results.some(
        (item) => item.model_id === run?.model_id && item.metrics.test_windows > 0,
      ),
    ).toBe(true)
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog')).toHaveCount(0)
    const viewExperiment = page
      .getByRole('row')
      .filter({ hasText: 'Offline target-only pilot' })
      .getByRole('button', { name: 'View experiment', exact: true })
      .first()
    await viewExperiment.scrollIntoViewIfNeeded()
    const listScroll = await page.evaluate(() => window.scrollY)
    await viewExperiment.click()
    const experimentDialog = page.getByRole('dialog', {
      name: /^Offline target-only pilot/,
    })
    await expect(experimentDialog).toBeVisible()
    await expect(experimentDialog).toBeInViewport()
    await expect(page.locator('.research-detail-modal')).toHaveCSS('opacity', '1')
    await experimentDialog.getByText(/^Frozen dataset:/).click()
    await experimentDialog
      .getByRole('button', { name: 'Visualize member', exact: true })
      .first()
      .click()
    await expect(
      page.getByRole('dialog', { name: 'Recording visualization', exact: true }),
    ).toBeVisible()
    await page
      .getByRole('dialog', { name: 'Recording visualization', exact: true })
      .getByRole('button', { name: 'Close', exact: true })
      .click()
    await expect(experimentDialog).toBeVisible()
    await expect(experimentDialog).toBeInViewport()
    await expect(page.locator('.research-detail-modal')).toHaveCSS('opacity', '1')
    await experimentDialog.locator('.cds--modal-content').evaluate((element) => {
      element.scrollTop = element.scrollHeight
    })
    expect(await page.evaluate(() => window.scrollY)).toBe(listScroll)
    await page.screenshot({ path: 'test-results/experiment-overlay.png' })
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(viewExperiment).toBeFocused()
    await page.getByRole('button', { name: 'Models', exact: true }).click()
    await expect(page.getByRole('caption')).toHaveText('Saved models')
    const targetModel = page.getByRole('row').filter({ hasText: 'Offline target-only pilot' })
    await targetModel.getByRole('button', { name: 'Use model', exact: true }).click()
    await expect(page.getByLabel('Channels', { exact: true })).toHaveCount(0)
    await page.getByRole('button', { name: 'Results', exact: true }).click()
    await page.getByRole('button', { name: 'View result', exact: true }).first().click()
    await expect(page.getByRole('caption').filter({ hasText: 'Confusion matrix' })).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Sync research to workspace', exact: true }),
    ).toBeDisabled()
    await expect(
      page.getByText(
        'Sign in under Cloud sync to publish this research. Local results remain available offline.',
      ),
    ).toBeVisible()
    if (process.env.MYOCONTROL_E2E_SCREENSHOTS === '1') {
      await page.screenshot({ path: 'test-results/research-demo.png' })
    }
    await page.getByRole('dialog').getByRole('button', { name: 'Close', exact: true }).click()
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    await page.getByRole('button', { name: 'Visualize', exact: true }).first().click()
    await expect(page.getByRole('dialog', { name: 'Recording visualization' })).toBeVisible()
    await expect(page.getByLabel('Gesture label timeline')).toBeVisible()
    await expect(page.getByRole('table', { name: 'Labelled intervals', exact: true })).toBeVisible()
    if (process.env.MYOCONTROL_E2E_SCREENSHOTS === '1') {
      await page.screenshot({ path: 'test-results/recording-labels.png' })
    }
    await page.getByRole('button', { name: 'View whole session', exact: true }).click()
    await expect(
      page.getByRole('dialog', { name: 'Session visualization', exact: true }),
    ).toBeVisible()
    await expect(page.getByLabel('Session recording labels')).toBeVisible()
    await expect(page.getByLabel('Selected session recording')).toBeVisible()
    await page.getByRole('button', { name: 'Close', exact: true }).click()
    await page.getByRole('button', { name: 'Close', exact: true }).click()
    await page.getByRole('button', { name: 'Experiments', exact: true }).click()
    await page.getByRole('button', { name: 'Choose saved recordings', exact: true }).click()
    const builder = page.getByLabel('Dataset builder', { exact: true })
    await builder.getByLabel('Dataset name', { exact: true }).fill('Saved explicit split')
    const groupSelect = builder.getByLabel('Participant and signal configuration', { exact: true })
    const targetGroup = await groupSelect
      .getByRole('option')
      .filter({ hasText: 'demo-target' })
      .first()
      .getAttribute('value')
    expect(targetGroup).toBeTruthy()
    await groupSelect.selectOption(targetGroup!)
    for (const gesture of ['rest', 'fist', 'finger spread', 'wrist flexion', 'wrist extension']) {
      const rows = builder.getByRole('row', { name: new RegExp(`^${gesture} `) })
      await rows.first().getByRole('combobox').selectOption('calibration')
      await rows.last().getByRole('combobox').selectOption('test')
    }
    await builder.getByRole('button', { name: 'Save frozen dataset', exact: true }).click()
    await expect(page.getByLabel('Saved dataset', { exact: true })).toContainText(
      'Saved explicit split',
    )
    await expect(
      page.getByRole('option', { name: 'Personalise source LDA', exact: true }),
    ).toBeEnabled()
    await application.close()
    application = await launch()
    page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Experiments', exact: true }).click()
    await expect(
      page.getByRole('cell', { name: /Offline target-only pilot/ }).first(),
    ).toBeVisible()
    const restored = await page.evaluate(async () =>
      window.myocontrol.request<import('../src/research').ResearchLibrary>('research_library'),
    )
    expect(restored.models.map((item) => item.sha256).sort()).toEqual(
      saved.models.map((item) => item.sha256).sort(),
    )
    expect(restored.results).toEqual(saved.results)
  } finally {
    await application.close()
  }
})

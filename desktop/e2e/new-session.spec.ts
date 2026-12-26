import { test, expect, _electron as electron } from '@playwright/test'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { seedRestSession } from './seed'

test('new-session wizard evaluates selected frozen models on identical test data', async () => {
  test.setTimeout(90000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-new-session-'))
  seedRestSession(profile)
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
    const fixture = await page.evaluate(async () => {
      const lib = await window.myocontrol.request<any>('research_library')
      const train = lib.datasets.find((d: any) => d.name === 'Rest workflow P2')
      const test = lib.datasets.find((d: any) => d.name === 'Test session fixture')
      for (const name of ['Frozen A', 'Frozen B'])
        await window.myocontrol.request('run_research', {
          dataset_id: train.id,
          condition: 'target_only',
          budget: 1,
          name,
        })
      const after = await window.myocontrol.request<any>('research_library')
      return {
        dataset: test.id,
        models: after.models.map((m: any) => ({ id: m.id, sha256: m.sha256 })),
      }
    })
    // Simulate acquisition only. Dataset persistence and all model evaluations are real.
    await app.evaluate(({ ipcMain }, dataset) => {
      const handlers = (ipcMain as any)._invokeHandlers
      const original = handlers.get('runtime:request')
      ipcMain.removeHandler('runtime:request')
      ipcMain.handle('runtime:request', (event, method, params) => {
        if (method !== 'start_guided_calibration') return original(event, method, params)
        if (!params.test_only || params.test_repetitions !== 2)
          throw Error('Expected test-only acquisition')
        return {
          id: 'test-capture',
          test_only: true,
          status: 'completed',
          phase: 'completed',
          participant_key: 'P2',
          dataset_id: dataset,
          recording_ids: [],
          message: 'Test session ready',
          total_steps: 10,
          step: 10,
          remaining_seconds: 0,
        }
      })
    }, fixture.dataset)
    await page.getByRole('button', { name: 'Experiments', exact: true }).click()
    await page.getByRole('button', { name: 'Test models in a new session', exact: true }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByText('Frozen A · target only', { exact: true }).click()
    await dialog.getByText('Frozen B · target only', { exact: true }).click()
    await dialog.getByRole('button', { name: 'Enter port manually', exact: true }).click()
    await dialog.getByLabel('Bluetooth serial port or manual address').fill('COM254')
    await dialog.getByRole('button', { name: 'Continue to test recording' }).click()
    await expect(dialog.getByLabel('New calibration repetitions per gesture')).toHaveCount(0)
    await dialog.getByLabel('Electrode placement / session note').fill('New session test fixture')
    await dialog.getByRole('button', { name: 'Start guided recording' }).click()
    await dialog.getByRole('button', { name: 'Use this test session' }).click()
    await dialog.getByRole('button', { name: 'Evaluate selected models' }).click()
    await expect(
      dialog.getByText('Saved in Experiments: MAL-Session2 · Frozen B', { exact: true }),
    ).toBeVisible()
    const lib = await page.evaluate(() => window.myocontrol.request<any>('research_library'))
    const runs = lib.runs.filter((r: any) => r.name.startsWith('MAL-Session2'))
    expect(runs).toHaveLength(2)
    expect(
      runs.every((r: any) => r.kind === 'evaluate' && r.status === 'succeeded' && r.budget === 0),
    ).toBeTruthy()
    expect(lib.models.map((m: any) => ({ id: m.id, sha256: m.sha256 }))).toEqual(fixture.models)
    const results = lib.results.filter((r: any) => runs.some((run: any) => run.result_id === r.id))
    expect(results[0].test_recording_ids).toEqual(results[1].test_recording_ids)
    await page.screenshot({ path: 'test-results/new-session.png' })
  } finally {
    await app.close()
  }
})

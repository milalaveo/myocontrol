import { test, expect, _electron as electron } from '@playwright/test'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'
import { seedRestSession } from './seed'

test('saved-data personalisation offers rest capture and retains explicit binding across navigation', async () => {
  test.setTimeout(90000)
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-rest-workflow-'))
  seedRestSession(profile)
  const env = Object.fromEntries(
    Object.entries(process.env).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  )
  delete env.ELECTRON_RUN_AS_NODE
  Object.assign(env, { MYOCONTROL_PROFILE: profile, MYOCONTROL_E2E: '1' })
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
    await page.evaluate(() =>
      window.myocontrol.request('use_pretrained_model', { catalog_id: 'db2-two-stage-lda-4ch' }),
    )
    const library = await page.evaluate(() =>
      window.myocontrol.request<import('../src/research').ResearchLibrary>('research_library'),
    )
    const dataset = library.datasets.find((d) => d.name === 'Rest workflow P2')!
    const source = library.models.find((m) => m.name.includes('Two-stage'))!
    const selectSaved = async () => {
      await page.getByRole('button', { name: 'Train a model', exact: true }).click()
      await page.getByLabel('Calibration data', { exact: true }).selectOption('saved')
      await page.getByLabel('Saved dataset', { exact: true }).selectOption(dataset.id)
      await page.getByLabel('Source model', { exact: true }).selectOption(source.id)
    }
    await selectSaved()
    const rest = page.getByLabel('Separate rest reference', { exact: true })
    await expect(rest).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Run personalisation', exact: true }),
    ).toBeDisabled()
    await page.getByRole('button', { name: 'Enter port manually', exact: true }).click()
    await page.getByLabel('Bluetooth serial port or manual address').fill('COM254')
    await rest.getByLabel('Electrode setup ID').fill('P2-session-1')
    const recording = await page.evaluate(async () =>
      (await window.myocontrol.request<import('../src/types').Library>('recordings')).items.find(
        (r) => r.sample_count === 10000,
      )!,
    )
    // Simulate only the capture boundary. Binding, QC, persistence and adaptation use the real runtime.
    await app.evaluate(({ ipcMain, BrowserWindow }, recordingId) => {
      const original = (
        ipcMain as unknown as { _invokeHandlers: Map<string, (...args: any[]) => any> }
      )._invokeHandlers.get('runtime:request')!
      ipcMain.removeHandler('runtime:request')
      ipcMain.handle('runtime:request', async (event, method, params) => {
        if (method !== 'start_capture') return original(event, method, params)
        if (
          params.participant_key !== 'P2' ||
          params.duration_seconds !== 10 ||
          params.draft !== false ||
          params.gesture !== null ||
          JSON.stringify(params.channels) !== '[0,1,2,3]'
        )
          throw new Error('Invalid rest capture request')
        const status = await original(event, 'status', {})
        const capture = {
          ...status,
          state: 'running',
          mode: 'capture',
          recording_id: recordingId,
          sample_count: 0,
        }
        const contents = BrowserWindow.getAllWindows()[0].webContents
        contents.send('runtime:event', { event: 'status', data: capture })
        setTimeout(
          () =>
            contents.send('runtime:event', {
              event: 'status',
              data: { ...capture, state: 'idle', sample_count: 10000 },
            }),
          350,
        )
        return capture
      })
    }, recording.id)
    await rest.getByRole('button', { name: 'Record 10 s of rest', exact: true }).click()
    await expect(rest.getByLabel('Separate 10-second recording')).toHaveValue(recording.id)
    await expect(rest).toContainText('10 seconds recorded')
    await rest.getByRole('button', { name: 'Use this rest recording', exact: true }).click()
    await expect(rest).toContainText('Rest ready for P2')
    await expect(
      page.getByRole('button', { name: 'Run personalisation', exact: true }),
    ).toBeEnabled()
    const bound = await page.evaluate(() =>
      window.myocontrol.request<import('../src/types').Status>('status'),
    )
    expect(bound.rest_reference?.participant_key).toBe('P2')
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    await selectSaved()
    await expect(rest).toContainText('Rest ready for P2')
    expect(
      (
        await page.evaluate(() =>
          window.myocontrol.request<import('../src/types').Status>('status'),
        )
      ).rest_reference?.id,
    ).toBe(bound.rest_reference?.id)
    await rest.getByLabel('Hand', { exact: true }).selectOption('left')
    await expect(
      page.getByRole('button', { name: 'Run personalisation', exact: true }),
    ).toBeDisabled()
    await rest.getByLabel('Separate 10-second recording').selectOption(recording.id)
    await rest.getByRole('button', { name: 'Use this rest recording', exact: true }).click()
    await expect(
      page.getByRole('button', { name: 'Run personalisation', exact: true }),
    ).toBeEnabled()
    await page.getByLabel('Experiment name (optional)').fill('Rest workflow adapted')
    await page.getByRole('button', { name: 'Run personalisation', exact: true }).click()
    await expect(
      page.getByRole('heading', { name: 'Rest workflow adapted', exact: true }),
    ).toBeVisible()
    await expect(page.getByText('Personalisation needs attention', { exact: true })).toHaveCount(0)
  } finally {
    await app.close()
  }
})

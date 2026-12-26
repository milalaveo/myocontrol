import { test, expect, _electron as electron, type ElectronApplication } from '@playwright/test'
import fs from 'node:fs/promises'
import { execFileSync } from 'node:child_process'
import os from 'node:os'
import path from 'node:path'

test('four-channel defaults, offline replay, persistence and renderer isolation', async () => {
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-e2e-'))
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
  let application: ElectronApplication = await launch()
  try {
    let page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await expect(page.getByText('4 channels / A1-A4 / 1000 Hz', { exact: true })).toBeAttached()
    await expect(page.getByLabel('Sample rate', { exact: true })).toHaveCount(0)
    expect(
      await page.evaluate(() => ({
        require: typeof (window as unknown as { require?: unknown }).require,
        storage: Object.keys(localStorage),
      })),
    ).toEqual({ require: 'undefined', storage: [] })
    await expect(
      page.getByRole('button', { name: 'Start recognition', exact: true }),
    ).toBeDisabled()
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    const fixture = path.join(profile, 'four-channel.json')
    await fs.writeFile(
      fixture,
      JSON.stringify({
        format: 'myocontrol-signal-v1',
        sample_rate_hz: 1000,
        channel_map: [0, 1, 2, 3],
        source_kind: 'synthetic',
        source_name: 'Isolated test',
        source_version: '1',
        units: 'dataset-native',
        samples: Array.from({ length: 4000 }, (_, i) => [i % 17, i % 19, i % 23, i % 29]),
      }),
    )
    await application.evaluate(({ dialog }, file) => {
      dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [file] })
    }, fixture)
    await page.getByRole('button', { name: 'Import signal JSON', exact: true }).click()
    await expect(page.getByText('synthetic', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Replay', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Pause', exact: true })).toBeEnabled()
    await page.getByRole('button', { name: 'Pause', exact: true }).click()
    await expect(page.getByRole('button', { name: 'Resume', exact: true })).toBeEnabled()
    await expect(page.getByRole('heading', { name: 'Replay', exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Stop replay', exact: true }).click()
    await page.screenshot({ path: 'test-results/workspace.png' })
    await application.close()
    application = await launch()
    page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    await expect(page.getByRole('caption')).toHaveText('Local recordings (1)')
    await expect(page.getByText('synthetic', { exact: true })).toBeVisible()
  } finally {
    await application.close()
  }
})

test('sensor selector rescans without fake ports and remembers the explicit choice', async () => {
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-sensor-e2e-'))
  const env = {
    ...Object.fromEntries(
      Object.entries(process.env).filter(
        (entry): entry is [string, string] => entry[1] !== undefined,
      ),
    ),
    MYOCONTROL_PROFILE: profile,
    MYOCONTROL_E2E: '1',
  }
  delete (env as Record<string, string>).ELECTRON_RUN_AS_NODE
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
    await expect(page.getByText('Turn on your BITalino and keep it nearby.')).not.toBeVisible()
    await expect(page.getByLabel('Bluetooth serial port or manual address')).not.toBeVisible()
    await page.getByRole('button', { name: 'How to connect BITalino', exact: true }).click()
    await expect(page.getByText('Turn on your BITalino and keep it nearby.')).toBeVisible()
    await page.getByRole('button', { name: 'How to connect BITalino', exact: true }).click()
    await page.getByRole('button', { name: 'Enter port manually', exact: true }).click()
    await expect(page.getByLabel('Bluetooth serial port or manual address')).toHaveValue('')
    // A controlled OS-discovery boundary; no real radio, pairing or port is opened in this UI test.
    await application.evaluate(({ ipcMain }) => {
      let scans = 0
      ipcMain.removeHandler('runtime:request')
      ipcMain.handle('runtime:request', (_event, method: string) => {
        if (method !== 'scan_sensors') throw new Error('Unexpected test command')
        scans += 1
        return {
          devices:
            scans <= 2
              ? [
                  {
                    id: 'serial:COM254',
                    address: 'COM254',
                    name: 'BITalino fixture',
                    transport: 'bluetooth-serial',
                    selectable: true,
                    paired: true,
                    likely_sensor: true,
                  },
                  {
                    id: 'serial:COM253',
                    address: 'COM253',
                    name: 'Incoming fixture',
                    transport: 'bluetooth-serial',
                    selectable: false,
                    paired: true,
                    likely_sensor: false,
                  },
                ]
              : [],
          warnings: [],
          scope: 'test fixture',
        }
      })
    })
    await page.getByRole('button', { name: 'Scan sensors', exact: true }).click()
    await expect(page.getByRole('option', { name: /Incoming fixture/ })).toBeDisabled()
    await expect(page.getByLabel('Bluetooth serial port or manual address')).toHaveValue('')
    await page.getByLabel('Discovered sensor or serial port').selectOption('serial:COM254')
    await expect
      .poll(() => page.evaluate(() => window.myocontrol.sensorSelection()))
      .toEqual({ address: 'COM254', label: 'BITalino fixture' })
    const sensorOptions = page.getByRole('option', {
      name: 'BITalino fixture - COM254',
      exact: true,
    })
    await expect(sensorOptions).toHaveCount(1)
    await page.getByRole('button', { name: 'Rescan sensors', exact: true }).click()
    await expect(sensorOptions).toHaveCount(1)
    await expect(page.getByLabel('Discovered sensor or serial port')).toHaveValue('serial:COM254')
    await page.getByRole('button', { name: 'Rescan sensors', exact: true }).click()
    await expect(sensorOptions).toHaveCount(1)
    await expect(
      page.getByText(
        'No sensors or serial ports found. Pair the sensor in Bluetooth settings and rescan.',
      ),
    ).toBeVisible()
    await expect(page.getByLabel('Bluetooth serial port or manual address')).toHaveValue('COM254')
    await application.close()
    application = await launch()
    page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Enter port manually', exact: true }).click()
    await expect(page.getByLabel('Bluetooth serial port or manual address')).toHaveValue('COM254')
    await expect(page.getByLabel('Application updates')).toHaveCount(0)
    await expect(page.getByLabel('Application version')).toHaveText(/MyoControl \d+\.\d+\.\d+/)
    await page.setViewportSize({ width: 1100, height: 650 })
    // Exercise the real preload subscription without downloading or installing a package.
    await application.evaluate(({ BrowserWindow, ipcMain }) => {
      ipcMain.removeHandler('updates:install')
      ipcMain.handle('updates:install', () => {
        BrowserWindow.getAllWindows()[0].webContents.send('updates:status', {
          phase: 'installing',
          version: '0.1.0',
          nextVersion: '0.2.999',
          message: 'Closing the local runtime and restarting...',
        })
      })
      BrowserWindow.getAllWindows()[0].webContents.send('updates:status', {
        phase: 'downloading',
        version: '0.1.0',
        nextVersion: '0.2.999',
        progress: 42,
        message: 'Downloading update in the background...',
      })
    })
    const updates = page.getByRole('region', { name: 'Application updates' })
    await expect(updates).toContainText('MyoControl 0.2.999')
    await expect(page.getByLabel('Application version')).toHaveText('MyoControl 0.1.0')
    await expect(updates.getByRole('status')).toContainText('42%')
    await expect(updates.getByRole('button', { name: 'Install update' })).toHaveCount(0)
    await application.evaluate(({ BrowserWindow }) => {
      BrowserWindow.getAllWindows()[0].webContents.send('updates:status', {
        phase: 'ready',
        version: '0.1.0',
        nextVersion: '0.2.999',
        message: 'Update ready.',
      })
    })
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    const install = updates.getByRole('button', { name: 'Install update' })
    await expect(install).toBeEnabled()
    const navigation = page.getByRole('complementary', { name: 'Workspace navigation' })
    await expect
      .poll(() => navigation.evaluate((element) => element.scrollHeight > element.clientHeight))
      .toBe(true)
    // Tabbing into the expanded footer must scroll the fixed sidebar, including on short screens.
    await navigation.getByRole('button', { name: 'Cloud sync', exact: true }).focus()
    await page.keyboard.press('Tab')
    await expect(install).toBeFocused()
    await expect(install).toBeInViewport({ ratio: 1 })
    await install.click()
    await expect(updates).toContainText('Installing update')
    expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([])
  } finally {
    await application.close()
  }
})

test('personal calibration trains selected repetitions and restores the model after restart', async () => {
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-personal-e2e-'))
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
import numpy as np
from myocontrol_runtime.storage.store import Store
store = Store(Path(sys.argv[1]) / 'local')
meta = {'sample_rate_hz':1000, 'channel_map':[0,1,2,3], 'source_kind':'device', 'source_name':'BITalino', 'source_version':'e2e-fixture', 'units':'ADC counts'}
rng = np.random.default_rng(22)
for gesture, amplitude in [('rest',[1.5,1.5,1.5,1.5]),('fist',[6,8,2,3]),('finger_spread',[3,24,2,8]),('wrist_flexion',[3,2,24,4]),('wrist_extension',[2,3,4,24])]:
    for repetition in range(5):
        identifier = store.create(meta, 'fixture-participant', 'calibration', gesture)
        samples = np.rint(512 + rng.normal(size=(4000,4))*amplitude).tolist()
        store.append(identifier, 0, samples)
        store.finish(identifier, 'completed', 'Synthetic UI test fixture')
`,
      profile,
    ],
    { env: { ...process.env, PYTHONPATH: runtimeRoot }, windowsHide: true },
  )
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
  let application = await launch()
  try {
    let page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Recordings', exact: true }).click()
    // Keep the earlier model API compatible while the UI now uses explicit fixed splits.
    await page.evaluate(async () => {
      const library = await window.myocontrol.request<import('../src/types').Library>('recordings')
      await window.myocontrol.request('train_personal_model', {
        recording_ids: library.items.map((row) => row.id),
      })
    })
    const initial = await page.evaluate(
      async () => (await window.myocontrol.request<import('../src/types').Status>('status')).model,
    )
    expect(initial?.channels).toBe(4)
    expect(initial?.calibration?.test_repetitions).toEqual({
      rest: 1,
      fist: 1,
      finger_spread: 1,
      wrist_flexion: 1,
      wrist_extension: 1,
    })
    await application.close()
    application = await launch()
    page = await application.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    const restored = await page.evaluate(
      async () => (await window.myocontrol.request<import('../src/types').Status>('status')).model,
    )
    expect(restored).toEqual(initial)
    await page.getByRole('tab', { name: 'Live recognition', exact: true }).click()
    await page.getByRole('button', { name: 'Clear model', exact: true }).click()
    await expect
      .poll(() =>
        page.evaluate(
          async () =>
            (await window.myocontrol.request<import('../src/types').Status>('status')).model,
        ),
      )
      .toBeNull()
  } finally {
    await application.close()
  }
})

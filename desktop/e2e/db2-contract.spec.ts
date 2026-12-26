import { test, expect, _electron as electron } from '@playwright/test'
import fs from 'node:fs/promises'
import os from 'node:os'
import path from 'node:path'

test('empty ready-made catalog is explicit and incompatible RPC inputs are rejected', async () => {
  test.skip(
    !!process.env.MYOCONTROL_TEST_EXECUTABLE,
    'Empty asset override is development-test only',
  )
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-empty-'))
  const empty = path.join(profile, 'empty-assets')
  await fs.mkdir(empty)
  const env = Object.fromEntries(
    Object.entries(process.env).filter(
      (entry): entry is [string, string] => entry[1] !== undefined,
    ),
  )
  delete env.ELECTRON_RUN_AS_NODE
  Object.assign(env, {
    MYOCONTROL_PROFILE: profile,
    MYOCONTROL_E2E: '1',
    MYOCONTROL_E2E_PRETRAINED_DIR: empty,
  })
  const app = await electron.launch({ args: ['.'], env })
  try {
    const page = await app.firstWindow()
    await expect(page.getByText('Runtime connected', { exact: true })).toBeVisible()
    await page.getByRole('tab', { name: 'Live recognition', exact: true }).click()
    await page.getByRole('button', { name: 'Choose model', exact: true }).click()
    await expect(page.getByRole('dialog')).toContainText('No ready-made models are available')
    await expect(
      page.getByRole('button', { name: 'Use selected model', exact: true }),
    ).toBeDisabled()
    const errors = await page.evaluate(async () => {
      const failures: string[] = []
      for (const channels of [[0], [0, 1], [0, 1, 2], [0, 1, 2, 3, 4], [1, 0, 2, 3]]) {
        try {
          await window.myocontrol.request('start_capture', {
            address: 'COM254',
            participant_key: 'fixture',
            channels,
          })
        } catch (error) {
          failures.push(String(error))
        }
      }
      return failures
    })
    expect(errors).toHaveLength(5)
    expect(errors.every((message) => message.includes('4 physical channels'))).toBe(true)
  } finally {
    await app.close()
  }
})

test('five-class gated packages require separate rest before a device is opened', async () => {
  const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'myocontrol-gated-'))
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
    for (const id of ['db2-relative-rms-lda-4ch', 'db2-two-stage-lda-4ch']) {
      const error = await page.evaluate(async (catalog_id) => {
        await window.myocontrol.request('use_pretrained_model', { catalog_id })
        try {
          await window.myocontrol.request('start_live_recognition', {
            address: 'COM254',
            participant_key: 'fixture',
            channels: [0, 1, 2, 3],
          })
        } catch (failure) {
          return String(failure)
        }
        return ''
      }, id)
      expect(error).toContain('rest reference')
    }
    const recordings = await page.evaluate(() =>
      window.myocontrol.request<{ items: unknown[] }>('recordings'),
    )
    expect(recordings.items).toEqual([])
  } finally {
    await app.close()
  }
})

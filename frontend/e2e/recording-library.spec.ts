import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { expectNoPageOverflow, mockCloudApi, navigateTo, signIn } from './fixtures'

test('original recording opens actual labels and exports complete signal with provenance', async ({
  page,
}, testInfo) => {
  await mockCloudApi(page)
  const id = '77777777-7777-4777-8777-777777777777'
  const meta = {
    id,
    source_participant_key: 'demo-target-01',
    source_kind: 'synthetic',
    source_name: 'Labelled synthetic demo',
    source_version: '1',
    sample_rate_hz: 1000,
    channel_map: [0, 1],
    channel_count: 2,
    units: 'arbitrary',
    original_sha256: 'a'.repeat(64),
    original_sample_count: 400,
    available_end_sample: 400,
    received_samples: 400,
    part_count: 2,
    completeness: 'complete',
    original_recording_status: 'completed',
    received_at: '2026-11-28T12:00:00Z',
  }
  const segments = [
    {
      gesture_code: 'rest',
      role: 'calibration',
      repetition: 1,
      repetition_key: 'rest-1',
      start_sample: 0,
      end_sample: 200,
    },
    {
      gesture_code: 'fist',
      role: 'test',
      repetition: 1,
      repetition_key: 'fist-1',
      start_sample: 200,
      end_sample: 400,
    },
  ]
  await page.route('**/api/cloud/v1/recordings/library**', (route) => {
    const url = new URL(route.request().url())
    if (url.pathname.endsWith('/preview'))
      return route.fulfill({
        json: {
          recording: meta,
          stride: 100,
          scope: 'Display projection only',
          points: [0, 100, 200, 300].map((sample) => ({
            sample,
            values: [sample / 10, sample / 20],
          })),
        },
      })
    if (url.pathname.endsWith('/signal'))
      return route.fulfill({
        json: {
          ...meta,
          recording_id: id,
          format: 'myocontrol-signal-window-v1',
          start_sample: 0,
          end_sample: 400,
          next_start_sample: null,
          samples: Array.from({ length: 400 }, (_, sample) => [sample / 10, sample / 20]),
        },
      })
    if (url.pathname.endsWith(id)) return route.fulfill({ json: { ...meta, segments } })
    return route.fulfill({ json: { items: [meta], next_offset: null } })
  })
  await page.goto('/login')
  await signIn(page)
  await expect(page).toHaveURL(/\/experiments$/)
  await navigateTo(page, 'Recordings')
  await expect(page.getByText('demo-target-01', { exact: true })).toBeVisible()
  await expect(page.getByText('Upload complete', { exact: true })).toBeVisible()
  await page.getByRole('link', { name: 'Open visualization' }).click()
  await expect(page.getByRole('heading', { name: 'Recording visualization' })).toBeVisible()
  await expect(page.getByRole('table', { name: 'Labelled intervals' })).toContainText('Fist')
  await expect(page.getByRole('button', { name: /Fist: 0.20 to 0.40/ })).toBeVisible()
  await page.locator('.recording-channel-controls').getByText('A2', { exact: true }).click()
  await expect(page.getByRole('checkbox', { name: 'A2', exact: true })).not.toBeChecked()
  await expectNoPageOverflow(page)
  await page.screenshot({
    path: `test-results/recording-library-${testInfo.project.name}.png`,
    fullPage: true,
  })
  await page.getByRole('link', { name: 'Back to recordings' }).click()
  const downloading = page.waitForEvent('download')
  await page.getByRole('button', { name: `Download recording ${id}` }).click()
  const download = await downloading
  const exported = JSON.parse(await readFile((await download.path())!, 'utf8'))
  expect(exported.samples).toHaveLength(400)
  expect(exported.participant_key).toBe('demo-target-01')
  expect(exported.recording_id).toBe(id)
  expect(exported.segments.map((segment: { gesture: string }) => segment.gesture)).toEqual([
    'rest',
    'fist',
  ])
  expect(exported.purpose).toBe('research')
  expect(exported.segments.map((segment: { role: string }) => segment.role)).toEqual([
    'calibration',
    'test',
  ])
})

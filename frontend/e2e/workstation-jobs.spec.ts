import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'
import { expectNoPageOverflow, mockCloudApi, modelId, signIn } from './fixtures'

test('source jobs wait for a workstation, retry safely and link the published model', async ({
  page,
}) => {
  await mockCloudApi(page)
  const recordings = ['rest', 'fist', 'finger_spread'].map((gesture, index) => ({
    id: `source-${index}`,
    gesture_codes: [gesture],
    source_participant_key: 'source-participant',
    source_kind: 'synthetic',
    source_name: `Demo ${gesture}`,
    sample_rate_hz: 1000,
    channel_map: [0, 1],
    units: 'arbitrary',
    original_sample_count: 6000,
    available_end_sample: 6000,
    completeness: 'complete',
    original_recording_status: 'completed',
  }))
  await page.route('**/api/cloud/v1/recordings/library?*', (route) =>
    route.fulfill({ json: { items: recordings, next_offset: null } }),
  )
  let job: Record<string, unknown> | null = null
  let firstKey = ''
  let loseResponse = true
  await page.route('**/api/cloud/v1/research-jobs**', (route) => {
    if (route.request().method() === 'GET')
      return route.fulfill({ json: { items: job ? [job] : [], next_offset: null } })
    const body = route.request().postDataJSON()
    if (firstKey && !body.retry_of_id) expect(body.submission_key).toBe(firstKey)
    firstKey ||= body.submission_key
    job = {
      id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      specification: body.specification,
      status: 'queued',
      phase: null,
      error: null,
      receipt: null,
      created_at: '2026-11-28T12:00:00Z',
    }
    if (loseResponse) {
      loseResponse = false
      return route.fulfill({
        status: 503,
        json: { detail: 'Lost response; retry the same submission' },
      })
    }
    return route.fulfill({ status: 201, json: job })
  })
  await page.goto('/login')
  await signIn(page)
  await page.getByRole('link', { name: 'Train source models on a workstation' }).click()
  await expect(page.getByRole('heading', { name: 'Workstation jobs' })).toBeVisible()
  await page.getByLabel('Model family', { exact: true }).selectOption('svm')
  for (const recording of recordings)
    await page.getByText(new RegExp(recording.source_name)).click()
  await page.getByRole('button', { name: 'Queue source training', exact: true }).click()
  await expect(page.getByText('Lost response; retry the same submission')).toBeVisible()
  await page.getByRole('button', { name: 'Queue source training', exact: true }).click()
  await expect(page.getByRole('table', { name: 'Source training jobs' })).toContainText(
    'Waiting for a workstation',
  )
  job = { ...(job ?? {}), status: 'interrupted', error: 'Workstation lease expired' }
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByText('Workstation lease expired', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Retry as new job', exact: true }).click()
  await expect(page.getByRole('table', { name: 'Source training jobs' })).toContainText('queued')
  job = { ...(job ?? {}), status: 'succeeded', receipt: { model_ids: [modelId] } }
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByRole('link', { name: 'Open saved model', exact: true })).toHaveAttribute(
    'href',
    `/models/${modelId}`,
  )
  await expectNoPageOverflow(page)
})

test('downloaded source packages preserve original provenance identities', async ({ page }) => {
  await mockCloudApi(page)
  const originalModel = 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'
  const originalRun = 'cccccccc-cccc-4ccc-8ccc-cccccccccccc'
  const model = {
    id: originalModel,
    name: 'Workstation SVM',
    family: 'svm',
    condition: 'source_only',
    adaptation_method: 'none',
    parent_model_id: null,
    run_id: originalRun,
  }
  const artifact = {
    family: 'svm',
    feature_config: { version: 'test-fixture' },
    source_pool: { features: [[30.0]] },
  }
  const packageBytes = JSON.stringify({
    format: 'myocontrol-source-package-v1',
    model: { ...model, artifact },
    run: { id: originalRun, kind: 'source_train' },
    dataset: { id: 'original-dataset' },
  }).replace('[[30]]', '[[30.0]]')
  await page.route(`**/api/cloud/v1/models/${modelId}**`, (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/package'))
      return route.fulfill({ contentType: 'application/json', body: packageBytes })
    if (path.endsWith('/report'))
      return route.fulfill({
        json: {
          model,
          run: { id: originalRun, kind: 'source_train' },
          dataset: { id: 'original-dataset' },
        },
      })
    if (path.endsWith('/artifact')) return route.fulfill({ json: artifact })
    return route.fulfill({ json: { ...model, id: modelId } })
  })
  await page.goto('/login')
  await signIn(page)
  await page.goto(`/models/${modelId}`)
  const pending = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Download source package', exact: true }).click()
  const download = await pending
  const downloadedBytes = await readFile((await download.path())!, 'utf8')
  expect(downloadedBytes).toBe(packageBytes)
  const packageBody = JSON.parse(downloadedBytes)
  expect(packageBody.format).toBe('myocontrol-source-package-v1')
  expect(packageBody.model.id).toBe(originalModel)
  expect(packageBody.model.run_id).toBe(originalRun)
  expect(packageBody.model.artifact).toEqual(artifact)
})

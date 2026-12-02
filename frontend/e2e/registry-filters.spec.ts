import { expect, test } from '@playwright/test'
import { expectNoPageOverflow, mockCloudApi, signIn } from './fixtures'

test('registry filters match all pages, reset pagination and survive details, reload and errors', async ({
  page,
}, testInfo) => {
  await mockCloudApi(page)
  const runs = Array.from({ length: 52 }, (_, index) => ({
    id: `90000000-0000-4000-8000-${String(index).padStart(12, '0')}`,
    name: `Experiment ${index + 1}`,
    family: 'lda',
    condition: 'target_only',
    status: index < 26 ? 'queued' : 'failed',
    execution_location: 'local_workstation',
    target_participant_key: `participant-${index + 1}`,
    dataset_name: 'Calibration and independent test',
    source_kind: 'synthetic',
  }))
  let failNext = false
  await page.route(/\/api\/cloud\/v1\/runs(?:\/[^?]+)?(?:\?.*)?$/, async (route) => {
    const url = new URL(route.request().url())
    const id = url.pathname.split('/')[5]
    if (id) return route.fulfill({ json: runs.find((run) => run.id === id) })
    if (failNext) {
      failNext = false
      return route.fulfill({ status: 503, json: { detail: 'Registry temporarily unavailable' } })
    }
    const status = url.searchParams.get('status')
    const filtered = status ? runs.filter((run) => run.status === status) : runs
    const offset = Number(url.searchParams.get('offset'))
    const limit = Number(url.searchParams.get('limit'))
    return route.fulfill({
      json: {
        items: filtered.slice(offset, offset + limit),
        next_offset: offset + limit < filtered.length ? offset + limit : null,
      },
    })
  })
  await page.goto('/')
  await signIn(page)
  await expect(page.getByText('Experiment 1', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Next page', exact: true }).click()
  await expect(page).toHaveURL(/\/experiments\?page=2$/)
  await page.getByRole('button', { name: 'Filter experiments', exact: true }).click()
  await expect(
    page.getByRole('button', { name: 'Filter experiments', exact: true }),
  ).toHaveAttribute('aria-expanded', 'true')
  await page.getByLabel('Experiment status', { exact: true }).selectOption('failed')
  await page.getByRole('button', { name: 'Apply filter', exact: true }).click()
  await expect(page).toHaveURL(/\/experiments\?status=failed$/)
  // This match was absent from the first unfiltered page.
  await expect(page.getByText('Experiment 27', { exact: true })).toBeVisible()
  await expect(page.getByText('Experiment 1', { exact: true })).toHaveCount(0)
  await expectNoPageOverflow(page)
  const spacing = await page
    .getByRole('table', { name: 'Experiment history', exact: true })
    .locator('tbody td')
    .first()
    .evaluate((cell) => {
      const style = getComputedStyle(cell)
      return [parseFloat(style.paddingTop), parseFloat(style.paddingBottom)]
    })
  expect(spacing[0]).toBeGreaterThanOrEqual(12)
  expect(spacing[1]).toBeGreaterThanOrEqual(12)
  const rowHeights = await page
    .getByRole('table', { name: 'Experiment history', exact: true })
    .locator('thead tr, tbody tr')
    .evaluateAll((rows) => rows.map((row) => row.getBoundingClientRect().height))
  // Collapsed borders can add half a pixel to Carbon sortable headers.
  for (const height of rowHeights) expect(Math.abs(height - 64)).toBeLessThanOrEqual(0.5)
  await page.screenshot({ path: testInfo.outputPath('experiment-status-filter.png') })
  await page.getByRole('button', { name: 'Next page', exact: true }).click()
  await expect(page).toHaveURL(/\/experiments\?status=failed&page=2$/)
  await expect(page.getByText('Experiment 52', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Next page', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: `View ${runs[51].id}`, exact: true }).click()
  await expect(page.getByRole('heading', { name: 'Registry details' })).toBeVisible()
  await page.getByRole('button', { name: 'Back to experiments', exact: true }).click()
  await expect(page).toHaveURL(/\/experiments\?status=failed&page=2$/)
  await page.reload()
  await page.getByRole('button', { name: 'Filter experiments', exact: true }).click()
  await expect(page.getByLabel('Experiment status', { exact: true })).toHaveValue('failed')
  await page.keyboard.press('Escape')
  await expect(page.getByText('Experiment 52', { exact: true })).toBeVisible()
  failNext = true
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByText('Registry temporarily unavailable', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Refresh', exact: true }).click()
  await expect(page.getByText('Experiment 52', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Filter experiments', exact: true }).click()
  await page.getByLabel('Experiment status', { exact: true }).selectOption('running')
  await page.getByRole('button', { name: 'Apply filter', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'No experiments match these filters' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Filter experiments', exact: true }).click()
  await page.getByRole('button', { name: 'Reset filters', exact: true }).click()
  await expect(page).toHaveURL(/\/experiments$/)
  await expect(page.getByText('Experiment 1', { exact: true })).toBeVisible()
})

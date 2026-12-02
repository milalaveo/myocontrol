import { expect, test } from '@playwright/test'
import { expectNoPageOverflow, mockCloudApi, signIn } from './fixtures'

for (const collection of ['runs', 'models', 'results']) {
  const path = collection === 'runs' ? 'experiments' : collection
  const title =
    collection === 'runs' ? 'Experiment' : collection === 'models' ? 'Model' : 'Evaluation'
  test(`${path} searches and sorts across pages and restores URL state`, async ({ page }) => {
    await mockCloudApi(page)
    const rows = Array.from({ length: 60 }, (_, i) => ({
      id: `90000000-0000-4000-8000-${String(i).padStart(12, '0')}`,
      name: `Demo ${String(i).padStart(2, '0')}`,
      family: 'lda',
      condition: 'source_only',
      status: i < 30 ? 'queued' : 'failed',
      source_kind: 'synthetic',
      accuracy: i / 60,
      macro_f1: i / 60,
      published_at: '2026-12-01T10:00:00Z',
      execution_location: 'local_workstation',
    }))
    await page.route(
      new RegExp(`/api/cloud/v1/${collection}(?:/[^?]+)?(?:\\?.*)?$`),
      async (route) => {
        const url = new URL(route.request().url())
        const id = url.pathname.split('/')[5]
        if (id) return route.fulfill({ json: rows.find((row) => row.id === id) })
        let matches = rows.filter((row) =>
          row.name.toLowerCase().includes((url.searchParams.get('q') ?? '').toLowerCase()),
        )
        if (url.searchParams.has('status'))
          matches = matches.filter((row) => row.status === url.searchParams.get('status'))
        if (url.searchParams.get('sort_by') === 'name')
          matches.sort(
            (a, b) =>
              a.name.localeCompare(b.name) * (url.searchParams.get('sort_dir') === 'desc' ? -1 : 1),
          )
        const offset = Number(url.searchParams.get('offset'))
        const limit = Number(url.searchParams.get('limit'))
        return route.fulfill({
          json: {
            items: matches.slice(offset, offset + limit),
            next_offset: offset + limit < matches.length ? offset + limit : null,
          },
        })
      },
    )
    await page.goto(`/${path}`)
    await signIn(page)
    await expect(page.getByText('Demo 00', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Next page', exact: true }).click()
    const input = page.getByRole('searchbox', { name: `Search ${path}`, exact: true })
    await input.fill('Demo 59')
    await expect(page.getByText('Demo 59', { exact: true })).toBeVisible()
    await expect(page).not.toHaveURL(/page=2/)
    await expect(page.getByText('Demo 25', { exact: true })).toHaveCount(0)
    await input.fill('Demo')
    await expect(page.getByText('Demo 00', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: title, exact: true }).click()
    await expect(page.getByRole('columnheader', { name: title, exact: true })).toHaveAttribute(
      'aria-sort',
      'ascending',
    )
    await page.getByRole('button', { name: title, exact: true }).click()
    await expect(page.getByText('Demo 59', { exact: true })).toBeVisible()
    await expect(page.getByRole('columnheader', { name: title, exact: true })).toHaveAttribute(
      'aria-sort',
      'descending',
    )
    if (collection === 'runs') {
      await page.getByRole('button', { name: 'Filter experiments', exact: true }).click()
      await page.getByLabel('Experiment status', { exact: true }).selectOption('failed')
      await page.getByRole('button', { name: 'Apply filter', exact: true }).click()
      await expect(page.getByText('Demo 59', { exact: true })).toBeVisible()
    }
    await expectNoPageOverflow(page)
    await page.getByRole('button', { name: 'Next page', exact: true }).click()
    await expect(page.getByText('Demo 34', { exact: true })).toBeVisible()
    await page.reload()
    await expect(input).toHaveValue('Demo')
    await expect(page.getByText('Demo 34', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: title, exact: true }).click()
    await expect(page).not.toHaveURL(/sort_by=/)
    await expect(page).not.toHaveURL(/page=2/)
    await input.fill('nonexistent')
    await expect(
      page.getByRole('heading', { name: `No ${path} match these filters` }),
    ).toBeVisible()
    await input.fill('')
    if (collection === 'runs') {
      await page.getByRole('button', { name: 'Filter experiments', exact: true }).click()
      await page.getByRole('button', { name: 'Reset filters', exact: true }).click()
    }
    await expect(page.getByText('Demo 00', { exact: true })).toBeVisible()
  })
}

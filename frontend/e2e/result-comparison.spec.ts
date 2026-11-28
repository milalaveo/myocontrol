import { expect, test } from '@playwright/test'
import { expectNoPageOverflow, firstId, mockCloudApi, secondId, signIn } from './fixtures'

test('saved metrics compare only when target and frozen data match', async ({ page }) => {
  await mockCloudApi(page)
  let compatible = true
  await page.route('**/api/cloud/v1/results/*', (route) => {
    const id = new URL(route.request().url()).pathname.split('/').at(-1)
    return route.fulfill({
      json: {
        id,
        model_id: firstId,
        family: 'lda',
        condition: id === firstId ? 'source_only' : 'target_only',
        target_participant_id: 'target-01',
        target_participant_key: 'demo-target-01',
        manifest_id: firstId,
        manifest_sha256: compatible || id === firstId ? 'a'.repeat(64) : 'b'.repeat(64),
        accuracy: 0.8,
        macro_f1: 0.75,
        rest_false_activation_rate: 0.1,
        budget: id === firstId ? 0 : 1,
        source_kind: 'synthetic',
      },
    })
  })
  await page.goto('/login')
  await signIn(page)
  await expect(page).toHaveURL(/\/experiments$/)
  await page.goto(`/results/compare?ids=${firstId},${secondId}`)
  await expect(page.getByRole('table', { name: 'Evaluation comparison' })).toBeVisible()
  await expect(page.getByText('Synthetic engineering demo', { exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Open shared frozen dataset' })).toHaveAttribute(
    'href',
    `/datasets/${firstId}`,
  )
  await expectNoPageOverflow(page)
  compatible = false
  await page.reload()
  await expect(page.getByText(/do not share a verified frozen dataset/)).toBeVisible()
  await expect(page.getByRole('table', { name: 'Evaluation comparison' })).toHaveCount(0)
})

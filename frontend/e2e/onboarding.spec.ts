import { expect, test } from '@playwright/test'
import { expectNoPageOverflow, mockCloudApi, signIn } from './fixtures'

test('login introduction, platform downloads and quick guide work at every viewport', async ({
  page,
}, testInfo) => {
  await mockCloudApi(page)
  const root = 'https://github.com/milalaveo/myocontrol/releases/download/build-test/'
  await page.route('https://api.github.com/repos/milalaveo/myocontrol/releases/latest', (route) =>
    route.fulfill({
      json: {
        assets: [
          'MyoControl-test-windows-x64-setup.exe',
          'MyoControl-test-macos-arm64.dmg',
          'MyoControl-test-macos-x64.dmg',
        ].map((name) => ({ name, browser_download_url: root + name })),
      },
    }),
  )
  await page.goto('/login')
  await expect(page.getByRole('heading', { name: 'MyoControl', exact: true })).toBeVisible()
  await expect(page.getByText('Your research,')).toHaveCount(0)
  const photo = page.getByRole('img', { name: /participant wearing surface EMG/ })
  await expect(photo).toBeVisible()
  await expect
    .poll(() => photo.evaluate((image) => (image as HTMLImageElement).naturalWidth))
    .toBeGreaterThan(0)
  await expectNoPageOverflow(page)
  await page.screenshot({ path: `test-results/login-${testInfo.project.name}.png`, fullPage: true })
  await signIn(page)
  await expect(page).toHaveURL(/\/experiments$/)
  await expect(page.getByRole('heading', { name: 'Experiments', exact: true })).toBeVisible()
  const toggle = page.getByRole('button', { name: 'Open navigation', exact: true })
  if (await toggle.isVisible()) await toggle.click()
  const navigation = page.getByRole('navigation', { name: 'Research navigation' })
  await navigation.getByText('Download desktop', { exact: true }).click()
  await expect(navigation.getByRole('link', { name: /Windows/ })).toHaveAttribute(
    'href',
    root + 'MyoControl-test-windows-x64-setup.exe',
  )
  await expect(navigation.getByRole('link', { name: /Apple Silicon/ })).toHaveAttribute(
    'href',
    root + 'MyoControl-test-macos-arm64.dmg',
  )
  await expect(navigation.getByRole('link', { name: /Intel/ })).toHaveAttribute(
    'href',
    root + 'MyoControl-test-macos-x64.dmg',
  )
  await expect(navigation.getByRole('link', { name: /Linux/ })).toHaveCount(0)
  await page.screenshot({ path: `test-results/downloads-${testInfo.project.name}.png` })
  await page.keyboard.press('Escape')
  await expect(navigation.getByRole('link', { name: /Windows/ })).not.toBeVisible()
  await navigation.getByRole('link', { name: 'How it works?' }).click()
  await expect(page).toHaveURL(/\/how-it-works$/)
  await expect(page.getByRole('heading', { name: 'How it works', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: 'GitHub', exact: true })).toHaveAttribute(
    'href',
    'https://github.com/milalaveo/myocontrol',
  )
  await expectNoPageOverflow(page)
  await page.screenshot({ path: `test-results/guide-${testInfo.project.name}.png`, fullPage: true })
})

test('guide is public and release lookup failure preserves a working releases link', async ({
  page,
}) => {
  let authRequests = 0
  await page.route('**/api/**', (route) => {
    authRequests += 1
    return route.abort()
  })
  await page.route('https://api.github.com/repos/milalaveo/myocontrol/releases/latest', (route) =>
    route.fulfill({ status: 403, json: { message: 'Rate limit' } }),
  )
  await page.goto('/how-it-works')
  await expect(page.getByRole('heading', { name: 'How it works', exact: true })).toBeVisible()
  expect(authRequests).toBe(0)
  await page.getByText('Download desktop', { exact: true }).click()
  await expect(page.getByText('Open releases to choose an installer.')).toBeVisible()
  await expect(page.getByRole('link', { name: 'All releases on GitHub' })).toHaveAttribute(
    'href',
    'https://github.com/milalaveo/myocontrol/releases',
  )
  await expectNoPageOverflow(page)
})

import { useEffect, useRef, useState } from 'react'
import { ChevronDown, Download } from '@carbon/icons-react'
import { Button } from '@carbon/react'
import { latestReleaseApi, releasesUrl } from '../config/project'

const platforms = [
  { label: 'Windows', detail: '64-bit · Installer', suffix: '-windows-x64-setup.exe' },
  { label: 'macOS', detail: 'Apple Silicon · M1 or later', suffix: '-macos-arm64.dmg' },
  { label: 'macOS', detail: 'Intel · 64-bit', suffix: '-macos-x64.dmg' },
]

export default function DesktopDownload() {
  const container = useRef<HTMLDetailsElement>(null)
  const [open, setOpen] = useState(false)
  const [assets, setAssets] = useState<{ name: string; browser_download_url: string }[] | null>(
    null,
  )
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!open || assets || failed) return
    const controller = new AbortController()
    void fetch(latestReleaseApi, {
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(10_000)]),
    })
      .then(async (response) => {
        if (!response.ok) throw new Error('Release unavailable')
        const release = await response.json()
        if (!Array.isArray(release.assets)) throw new Error('Invalid release')
        setAssets(
          release.assets.filter(
            (asset: { name?: unknown; browser_download_url?: unknown }) =>
              typeof asset.name === 'string' &&
              typeof asset.browser_download_url === 'string' &&
              asset.browser_download_url.startsWith(
                'https://github.com/milalaveo/myocontrol/releases/download/',
              ),
          ),
        )
      })
      .catch(() => {
        if (!controller.signal.aborted) setFailed(true)
      })
    return () => controller.abort()
  }, [open, assets, failed])

  useEffect(() => {
    if (!open) return
    const dismiss = (event: PointerEvent) => {
      if (!container.current?.contains(event.target as Node) && container.current)
        container.current.open = false
    }
    document.addEventListener('pointerdown', dismiss)
    return () => document.removeEventListener('pointerdown', dismiss)
  }, [open])

  return (
    <details
      className="desktop-download"
      ref={container}
      onToggle={(event) => setOpen(event.currentTarget.open)}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && container.current) {
          event.stopPropagation()
          container.current.open = false
          container.current.querySelector('summary')?.focus()
        }
      }}
    >
      <Button as="summary" size="sm" kind="primary" renderIcon={ChevronDown}>
        <Download size={16} aria-hidden="true" />
        <span>Download desktop</span>
      </Button>
      <div className="desktop-download__options" aria-label="Desktop downloads">
        <p>Choose your computer</p>
        {!assets && !failed && <p role="status">Finding the latest installers…</p>}
        {assets &&
          platforms.map((platform) => {
            const asset = assets.find((item) => item.name.endsWith(platform.suffix))
            return asset ? (
              <a
                key={platform.suffix}
                href={asset.browser_download_url}
                onClick={() => {
                  if (container.current) container.current.open = false
                }}
              >
                <span>
                  {platform.label}
                  <small>{platform.detail}</small>
                </span>
                <Download size={16} aria-hidden="true" />
              </a>
            ) : null
          })}
        {failed && <p>Open releases to choose an installer.</p>}
        <a
          className="desktop-download__releases"
          href={releasesUrl}
          target="_blank"
          rel="noreferrer"
        >
          All releases on GitHub
        </a>
      </div>
    </details>
  )
}

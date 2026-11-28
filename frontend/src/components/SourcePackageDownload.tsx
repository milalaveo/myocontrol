import { useEffect, useRef, useState } from 'react'
import { Button, InlineNotification } from '@carbon/react'
import { ApiError, errorMessage } from '../services/http'
import { useAuth } from '../context/AuthContext'

export default function SourcePackageDownload({ modelId }: { modelId: string }) {
  const { expireSession } = useAuth()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])

  async function download() {
    const request = new AbortController()
    controller.current?.abort()
    controller.current = request
    setBusy(true)
    setError('')
    try {
      const response = await fetch(`/api/cloud/v1/models/${encodeURIComponent(modelId)}/package`, {
        credentials: 'same-origin',
        headers: { Accept: 'application/json', 'X-MyoControl-Web': '1' },
        signal: AbortSignal.any([request.signal, AbortSignal.timeout(20_000)]),
      })
      if (!response.ok) {
        const body = await response.json().catch(() => null)
        throw new ApiError(
          typeof body?.detail === 'string' ? body.detail : 'Could not download the source package.',
          response.status,
        )
      }
      if (!response.headers.get('Content-Type')?.startsWith('application/json'))
        throw new Error('The server returned an invalid model package.')
      // Preserve the server's exact numerical encoding; JSON rewriting changes signed pool digests.
      const payload = await response.blob()
      if (payload.size > 8_000_000)
        throw new Error('The source package exceeds the download limit.')
      const url = URL.createObjectURL(payload)
      const link = document.createElement('a')
      link.href = url
      link.download = `source-package-${modelId}.json`
      document.body.appendChild(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (cause) {
      if (!request.signal.aborted) {
        if (cause instanceof ApiError && cause.status === 401) expireSession()
        else setError(errorMessage(cause))
      }
    } finally {
      if (!request.signal.aborted) setBusy(false)
    }
  }

  return (
    <div className="actions">
      <Button size="sm" kind="tertiary" disabled={busy} onClick={() => void download()}>
        {busy ? 'Preparing source package…' : 'Download source package'}
      </Button>
      {error && (
        <InlineNotification
          kind="error"
          title="Package unavailable"
          subtitle={error}
          hideCloseButton
        />
      )}
    </div>
  )
}

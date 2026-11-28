import { useEffect, useState } from 'react'
import { Button } from '@carbon/react'
import { Download, Renew } from '@carbon/icons-react'
import type { UpdateStatus } from '../types'

export default function UpdatePanel({ active }: { active: boolean }) {
  const [update, setUpdate] = useState<UpdateStatus | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const unsubscribe = window.myocontrol.subscribeUpdates(setUpdate)
    void window.myocontrol
      .updateStatus()
      .then(setUpdate)
      .catch(() => {})
    return unsubscribe
  }, [])
  const showUpdate = update?.nextVersion && !['disabled', 'idle', 'checking'].includes(update.phase)
  const downloading = update && ['available', 'downloading'].includes(update.phase)
  return (
    <>
      <p aria-label="Application version">MyoControl {update?.version ?? '…'}</p>
      {update && showUpdate && (
        <section className="update-panel" aria-label="Application updates">
          <div className="update-panel__heading">
            <Download size={20} aria-hidden="true" />
            <h2>{update.phase === 'installing' ? 'Installing update' : 'Update available'}</h2>
          </div>
          <p className="update-panel__version">MyoControl {update.nextVersion}</p>
          <p role="status" aria-live="polite">
            {downloading
              ? `Downloading in the background · ${Math.floor(update.progress ?? 0)}%`
              : update.phase === 'ready'
                ? 'Ready to install. The app will restart.'
                : update.message}
          </p>
          {downloading && (
            <progress
              aria-label="Update download progress"
              max={100}
              value={update.progress ?? 0}
            />
          )}
          {update.phase === 'ready' ? (
            <Button
              size="sm"
              kind="primary"
              renderIcon={Renew}
              disabled={active}
              onClick={() => {
                setError('')
                void window.myocontrol
                  .installUpdate()
                  .catch((failure: unknown) =>
                    setError(
                      failure instanceof Error ? failure.message : 'Could not install the update',
                    ),
                  )
              }}
            >
              Install update
            </Button>
          ) : update.phase === 'error' ? (
            <Button
              size="sm"
              kind="ghost"
              onClick={() => {
                setError('')
                void window.myocontrol
                  .checkUpdates()
                  .then(setUpdate)
                  .catch(() => setError('Could not check for updates'))
              }}
            >
              Retry download
            </Button>
          ) : null}
          {update.phase === 'ready' && active && <p>Finish capture or replay before restarting.</p>}
          {error && <p role="alert">{error}</p>}
        </section>
      )}
    </>
  )
}

import { useState, type ChangeEvent } from 'react'
import type { PlayerTarget } from './playback'
import { SubdlSearch } from './SubdlSearch'
import type { usePlayback } from './usePlayback'

export type ActiveSubtitle = { src: string; label: string }

export function roomMediaUrl(target: PlayerTarget, resource: string) {
  const route = target.role === 'host' ? 'current' : 'guest'
  return '/api/rooms/' + route + '/' + encodeURIComponent(target.roomId) + '/' + resource
}

export function RoomSubtitles({ target, title, playback }: {
  target: PlayerTarget
  title: string
  playback: ReturnType<typeof usePlayback>
}) {
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')
  const subtitles = playback.sample?.subtitles
  const connected = playback.connection === 'connected' && !playback.pending

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const file = input.files?.[0]
    input.value = ''
    if (!file) return
    const body = new FormData()
    body.set('subtitle', file)
    setError('')
    setUploading(true)
    try {
      const response = await fetch(roomMediaUrl(target, 'subtitles'), {
        method: 'POST', body, signal: AbortSignal.timeout(12000),
      })
      if (!response.ok) {
        const result = await response.json().catch(() => null)
        throw new Error(result?.error ?? 'Could not add this subtitle file.')
      }
      playback.refresh()
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not add this subtitle file.')
    } finally {
      setUploading(false)
    }
  }

  return (
    <div className="subtitle-controls">
      {target.role === 'host' && (
        <div className="field">
          <label htmlFor="subtitle-file">Upload subtitles</label>
          <input id="subtitle-file" type="file" accept=".srt,.vtt" disabled={!connected || uploading}
            onChange={(event) => void upload(event)} />
        </div>
      )}
      <div className="field">
        <label htmlFor="subtitle-track">Subtitles for both viewers</label>
        <select id="subtitle-track" value={subtitles?.selected ?? ''} disabled={!connected || !subtitles?.tracks.length}
          onChange={(event) => playback.send({ action: 'subtitle', track_id: event.currentTarget.value || null })}>
          <option value="">Off</option>
          {subtitles?.tracks.map((track) => <option key={track.id} value={track.id}>{track.label}</option>)}
        </select>
      </div>
      {uploading && <p role="status">Adding subtitles…</p>}
      {error && <p role="alert">{error}</p>}
      {target.role === 'host' && (
        <SubdlSearch roomId={target.roomId} title={title} connected={connected && !uploading}
          onImported={playback.refresh} />
      )}
    </div>
  )
}

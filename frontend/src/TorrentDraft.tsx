import { useState, type FormEvent } from 'react'
import { chooseTorrentFile, torrentMessage, useTorrentMediaRetry, useTorrentStatus, type TorrentStatus } from './torrents'

export function TorrentDraft({
  draft, busy, connected, onCancel, onCreate,
}: {
  draft: TorrentStatus
  busy: boolean
  connected: boolean
  onCancel: () => void
  onCreate: (duration: number) => void
}) {
  const { status, setStatus, error } = useTorrentStatus(draft.id, draft)
  const retry = useTorrentMediaRetry(draft.id)
  const [selected, setSelected] = useState('')
  const [duration, setDuration] = useState(0)
  const [selecting, setSelecting] = useState(false)
  const [selectionError, setSelectionError] = useState('')
  const message = torrentMessage(status)
  const failure = error || retry.error || selectionError
  const files = status?.files

  async function choose(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected || selecting) return
    setSelecting(true)
    setSelectionError('')
    try {
      setStatus(await chooseTorrentFile(draft.id, Number(selected)))
    } catch (cause) {
      setSelectionError(cause instanceof Error ? cause.message : 'Could not select the torrent file.')
    } finally {
      setSelecting(false)
    }
  }

  return (
    <div className="panel">
      {files && files.length > 1 && !status?.stream_url && status?.state === 'ready' && (
        <form className="field" onSubmit={(event) => void choose(event)}>
          <label htmlFor="torrent-file">Video to watch</label>
          <select id="torrent-file" value={selected} onChange={(event) => setSelected(event.target.value)}>
            <option value="" disabled>Choose a video</option>
            {files.map((file) => <option key={file.index} value={file.index}>{file.path}</option>)}
          </select>
          <button type="submit" disabled={!selected || selecting}>Check selected video</button>
        </form>
      )}
      {status?.stream_url && !failure && (
        <>
          <video
            key={retry.attempt}
            hidden
            src={status.stream_url}
            preload="metadata"
            onLoadedMetadata={(event) => {
              const seconds = event.currentTarget.duration
              if (Number.isFinite(seconds) && seconds > 0) setDuration(seconds)
              else setSelectionError("This MP4's duration could not be determined.")
            }}
            onError={(event) => {
              setDuration(0)
              void retry.onError(event.currentTarget.error?.code ?? 0)
            }}
          />
          {!message && <p role="status">{duration ? 'Video checked. Create the room to get an invite.' : 'Checking video duration…'}</p>}
        </>
      )}
      {message && <p role="status">{message}</p>}
      {status && status.files === null && !failure && (
        <div className="setup-step">
          {status.known_peers !== undefined && (
            <p>{status.peers} connected · {status.known_peers} known</p>
          )}
          {status.state === 'waiting_for_peers' && status.tracker_count === 0 && (
            <p>This link has no tracker addresses. If discovery stalls, try the original magnet with trackers or the .torrent file.</p>
          )}
        </div>
      )}
      {failure && <p role="alert">{failure}</p>}
      <div className="panel-actions">
        <button type="button" disabled={!duration || !connected || busy || !!failure} onClick={() => onCreate(duration)}>
          {busy ? 'Creating room…' : 'Create room'}
        </button>
        <button type="button" className="secondary" disabled={busy} onClick={onCancel}>Change source</button>
      </div>
    </div>
  )
}

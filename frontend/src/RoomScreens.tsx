import { useEffect, useRef, useState, type FormEvent } from 'react'
import { InviteGuest } from './InviteGuest'
import { prepareLocalVideo, readDuration, type RoomFile } from './localVideo'
import type { PlayerTarget } from './playback'
import { ConnectionPanel } from './screens'
import { isConnected, type ConnectionSetup } from './status'
import { TorrentDraft } from './TorrentDraft'
import { discardTorrent, prepareTorrent, type TorrentStatus } from './torrents'
import {
  createRoom, createSharedRoom, currentRoom, endRoom, roomSources, type HostedRoom, type SourceKind,
} from './rooms'

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'The room request failed. Try again.'
}

export function HostScreen({
  initialSource, connection, onOpenPlayer, onFile, onRoomEnded,
}: {
  initialSource?: SourceKind
  connection: ConnectionSetup
  onOpenPlayer: (target: PlayerTarget) => void
  onFile: (file: RoomFile) => void
  onRoomEnded: (roomId: string) => void
}) {
  const [source, setSource] = useState<SourceKind>(initialSource ?? 'video')
  const [room, setRoom] = useState<HostedRoom | null>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [statusFailed, setStatusFailed] = useState(false)
  const [checkingFile, setCheckingFile] = useState<number | null>(null)
  const [copyingFile, setCopyingFile] = useState<number | null>(null)
  const [draft, setDraft] = useState<TorrentStatus | null>(null)
  const videoCheck = useRef<AbortController | null>(null)
  const connected = isConnected(connection.status)
  const network = connection.status.kind === 'ready' ? connection.status.network.tailnet : undefined

  useEffect(() => () => videoCheck.current?.abort(), [])

  useEffect(() => {
    if (busy) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function refresh() {
      try {
        const next = await currentRoom(controller.signal)
        if (!controller.signal.aborted) {
          setRoom(next)
          setStatusFailed(false)
        }
      } catch {
        if (!controller.signal.aborted) setStatusFailed(true)
      }
      if (!controller.signal.aborted) timer = setTimeout(refresh, 2500)
    }
    void refresh()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [busy])

  async function host(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy || !connected) return
    const form = new FormData(event.currentTarget)
    const file = form.get('file')
    const name = file instanceof File ? file.name : ''
    setError('')
    setBusy(true)
    const controller = new AbortController()
    videoCheck.current = controller
    try {
      if (source === 'video') {
        if (!(file instanceof File)) throw new Error('Choose an MP4.')
        if (form.get('video-mode') === 'shared') {
          const duration = await readDuration(file, controller.signal)
          setCopyingFile(0)
          setRoom(await createSharedRoom(file, duration, controller.signal, setCopyingFile))
        } else {
          setCheckingFile(0)
          const localVideo = await prepareLocalVideo(file, controller.signal, setCheckingFile)
          controller.signal.throwIfAborted()
          setCheckingFile(null)
          const next = await createRoom({ source: { kind: 'video', name, local_video: localVideo } })
          onFile({ roomId: next.id, file })
          setRoom(next)
        }
      } else {
        const picked = source === 'magnet' ? String(form.get('magnet') ?? '') : file
        if (typeof picked !== 'string' && !(picked instanceof File)) throw new Error('Choose a .torrent file.')
        setDraft(await prepareTorrent(picked, controller.signal))
      }
    } catch (cause) {
      if (!controller.signal.aborted) setError(errorMessage(cause))
    } finally {
      setCheckingFile(null)
      setCopyingFile(null)
      setBusy(false)
      videoCheck.current = null
    }
  }

  async function hostTorrent(duration: number) {
    if (!draft || busy || !connected) return
    setBusy(true)
    setError('')
    try {
      setRoom(await createRoom({ torrent_session: draft.id, duration }))
      setDraft(null)
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy(false)
    }
  }

  async function closeRoom(id: string) {
    setBusy(true)
    setError('')
    try {
      setRoom(await endRoom(id))
      onRoomEnded(id)
    } catch (cause) {
      setError(errorMessage(cause))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="screen" aria-labelledby="host-title">
      <header className="screen-header">
        <h1 id="host-title">Host a room</h1>
        <p>Choose what to watch, then invite one person.</p>
      </header>
      {!connected && <ConnectionPanel connection={connection} role="host" />}
      {room ? (
        <div className="panel">
          <div className="network-line">
            <h2 className="room-title">{room.source.title}</h2>
            <span className="status" data-state={room.guest_joined ? 'ready' : 'checking'} role="status">
              {room.guest_joined ? 'Guest joined' : 'Waiting for your guest'}
            </span>
          </div>
          {room.invite && <InviteGuest key={room.id} code={room.invite} network={network} joined={room.guest_joined} />}
          <div className="panel-actions">
            {(room.source.local_video || room.torrent_session) && (
              <button type="button" className="secondary" disabled={busy} onClick={() => onOpenPlayer({ role: 'host', roomId: room.id })}>
                Open player
              </button>
            )}
            <button type="button" className="secondary" disabled={busy} onClick={() => void closeRoom(room.id)}>
              {busy ? 'Ending room…' : 'End room'}
            </button>
          </div>
          {error && <p role="alert">{error}</p>}
          {statusFailed && <p role="status">Room status is temporarily unavailable.</p>}
        </div>
      ) : draft ? (
        <>
          <TorrentDraft
            key={draft.id}
            draft={draft}
            busy={busy}
            connected={connected}
            onCreate={(duration) => void hostTorrent(duration)}
            onCancel={() => {
              void discardTorrent(draft.id)
              setDraft(null)
              setError('')
            }}
          />
          {error && <p role="alert">{error}</p>}
        </>
      ) : (
        <form className="panel" onSubmit={host} hidden={!connected && !busy}>
          <fieldset className="source-picker" disabled={busy}>
            <legend>Video source</legend>
            <div className="source-options">
              {roomSources.map(({ id, label }) => (
                <label className="source-option" key={id}>
                  <input
                    type="radio" name="source" value={id}
                    checked={source === id} onChange={() => setSource(id)}
                  />
                  <span>{label}</span>
                </label>
              ))}
            </div>
          </fieldset>
          {source === 'magnet' ? (
            <div className="field">
              <label htmlFor="magnet">Paste a magnet link</label>
              <input id="magnet" name="magnet" required disabled={busy} maxLength={4096} placeholder="magnet:?xt=…" spellCheck={false} />
            </div>
          ) : (
            <div className="field" key={source}>
              <label htmlFor="source-file">{source === 'torrent' ? 'Choose a .torrent file' : 'Choose an MP4'}</label>
              <input id="source-file" name="file" type="file" required disabled={busy} accept={source === 'torrent' ? '.torrent' : '.mp4,video/mp4'} />
            </div>
          )}
          {source === 'video' && (
            <fieldset className="source-picker" disabled={busy}>
              <legend>How will your guest watch?</legend>
              <div className="source-options">
                <label className="source-option">
                  <input type="radio" name="video-mode" value="shared" defaultChecked />
                  <span>Stream to my guest</span>
                </label>
                <label className="source-option">
                  <input type="radio" name="video-mode" value="local" />
                  <span>We both have a copy</span>
                </label>
              </div>
              <p className="field-note">Streaming makes a temporary copy on this laptop for the room.</p>
            </fieldset>
          )}
          <div className="panel-actions">
            <button type="submit" disabled={!connected || busy || room === undefined}>
              {copyingFile !== null ? 'Copying MP4… ' + copyingFile + '%' :
                checkingFile !== null ? 'Checking MP4… ' + checkingFile + '%' :
                busy ? 'Preparing video…' : source === 'video' ? 'Create room' : 'Check torrent'}
            </button>
            {copyingFile !== null && (
              <button type="button" className="secondary" onClick={() => videoCheck.current?.abort()}>Cancel copy</button>
            )}
          </div>
          {(error || statusFailed) && <p role="alert">{error || 'The local app could not load room status.'}</p>}
        </form>
      )}
    </section>
  )
}

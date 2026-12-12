import { useCallback, useEffect, useRef, useState, type ChangeEvent } from 'react'
import { prepareLocalVideo, type RoomFile } from './localVideo'
import { restoreRoom, roomUnavailable, type PlayerTarget } from './playback'
import type { LocalVideo, Room } from './rooms'
import { RoomSubtitles, roomMediaUrl, type ActiveSubtitle } from './RoomSubtitles'
import { torrentMessage, useTorrentMediaRetry, useTorrentStatus } from './torrents'
import { usePlayback } from './usePlayback'
import { VideoPlayer } from './VideoPlayer'

export function PlayerScreen({
  target, roomFile, onFile,
}: {
  target: PlayerTarget | null
  roomFile: RoomFile | null
  onFile: (file: RoomFile) => void
}) {
  const [room, setRoom] = useState<Room>()
  const [message, setMessage] = useState('')

  useEffect(() => {
    if (!target) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined

    async function load(saved: PlayerTarget) {
      try {
        const next = await restoreRoom(saved, controller.signal)
        if (!controller.signal.aborted) setRoom(next)
      } catch (error) {
        if (controller.signal.aborted) return
        if (roomUnavailable(error)) {
          setMessage(error instanceof Error ? error.message : 'This room has ended.')
        } else {
          setMessage('Reconnecting to the room…')
          timer = setTimeout(() => void load(saved), 1000)
        }
      }
    }
    void load(target)
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [target])

  return (
    <section className="screen player-screen" aria-labelledby="player-title">
      <header className="screen-header">
        {target && room && (
          <a className="back-link" href={target.role === 'host' ? '#host' : '#join'}>
            <span aria-hidden="true">←</span> Back to room
          </a>
        )}
        <h1 className="room-title" id="player-title">{room?.source.title || 'Player'}</h1>
      </header>
      {target && room && (room.source.local_video || room.torrent_session) ? (
        <RoomPlayer
          target={target}
          room={room}
          file={roomFile?.roomId === room.id ? roomFile.file : undefined}
          onFile={onFile}
        />
      ) : (
        <div className="panel">
          {target ? (
            <p role="status">{room ? 'This room has no playable source.' : message || 'Opening room…'}</p>
          ) : (
            <p>Host or join a room, then select Open player.</p>
          )}
          <div className="panel-actions">
            <a href="#host">Host a room</a>
            <a href="#join">Join a room</a>
          </div>
        </div>
      )}
    </section>
  )
}

function RoomPlayer({
  target, room, file, onFile,
}: {
  target: PlayerTarget
  room: Room
  file: File | undefined
  onFile: (file: RoomFile) => void
}) {
  const playback = usePlayback(target)
  if (playback.connection === 'closed') {
    return (
      <div className="panel">
        <p role="status">{playback.message}</p>
        <a href={target.role === 'host' ? '#host' : '#join'}>Back to the room screen</a>
      </div>
    )
  }

  const status = {
    connecting: 'Getting playback position…',
    connected: 'Connected to room',
    reconnecting: 'Reconnecting to the room…',
  }[playback.connection]
  const subtitles = playback.sample?.subtitles
  const activeTrack = subtitles?.tracks.find((track) => track.id === subtitles.selected)
  const subtitle = activeTrack && {
    label: activeTrack.label,
    src: roomMediaUrl(target, 'subtitles/' + encodeURIComponent(activeTrack.id)),
  }

  return (
    <div className="panel theater-panel">
      <span className="status" role="status" data-state={playback.connection}>{status}</span>
      {room.torrent_session && room.source.torrent_video ? (
        <TorrentPlayer
          id={room.torrent_session}
          title={room.source.title}
          duration={room.source.torrent_video.duration}
          playback={playback}
          subtitle={subtitle}
        />
      ) : room.source.shared_video && room.source.local_video ? (
        <SharedPlayer
          source={roomMediaUrl(target, 'video')}
          title={room.source.title}
          duration={room.source.local_video.duration}
          playback={playback}
          subtitle={subtitle}
        />
      ) : room.source.local_video && (
        <LocalPlayer
          roomId={target.roomId}
          details={room.source.local_video}
          title={room.source.title}
          file={file}
          onFile={onFile}
          playback={playback}
          subtitle={subtitle}
        />
      )}
      <RoomSubtitles key={room.id} target={target} title={room.source.title} playback={playback} />
      {playback.message && <p role="alert">{playback.message}</p>}
    </div>
  )
}

function LocalPlayer({
  roomId, details, title, file, onFile, playback, subtitle,
}: {
  roomId: string
  details: LocalVideo
  title: string
  file: File | undefined
  onFile: (file: RoomFile) => void
  playback: ReturnType<typeof usePlayback>
  subtitle?: ActiveSubtitle
}) {
  const [progress, setProgress] = useState<number | null>(null)
  const [fileError, setFileError] = useState('')
  const selection = useRef<AbortController | null>(null)
  useEffect(() => () => selection.current?.abort(), [])

  async function selectFile(event: ChangeEvent<HTMLInputElement>) {
    const input = event.currentTarget
    const selected = input.files?.[0]
    input.value = ''
    if (!selected) return
    selection.current?.abort()
    const controller = new AbortController()
    selection.current = controller
    setProgress(0)
    setFileError('')
    try {
      const result = await prepareLocalVideo(selected, controller.signal, setProgress)
      if (controller.signal.aborted) return
      if (result.sha256 !== details.sha256) {
        setFileError('This MP4 differs from the host’s copy. Choose the same file to join playback.')
        return
      }
      onFile({ roomId, file: selected })
    } catch (error) {
      if (!controller.signal.aborted) {
        setFileError(error instanceof Error ? error.message : 'The app could not check this MP4.')
      }
    } finally {
      if (!controller.signal.aborted) setProgress(null)
    }
  }

  if (file) {
    return <VideoPlayer source={file} title={title} duration={details.duration} playback={playback} subtitle={subtitle} />
  }

  return (
    <div className="field">
      <label htmlFor="player-file">Choose your copy of the MP4</label>
      <input id="player-file" type="file" accept=".mp4,video/mp4" onChange={(event) => void selectFile(event)} />
      {progress === null && <p>After a refresh, select the file again to catch up to the room.</p>}
      {progress !== null && <p role="status">Checking MP4… {progress}%</p>}
      {fileError && <p role="alert">{fileError}</p>}
    </div>
  )
}

function SharedPlayer({ source, title, duration, playback, subtitle }: {
  source: string
  title: string
  duration: number
  playback: ReturnType<typeof usePlayback>
  subtitle?: ActiveSubtitle
}) {
  const [attempt, setAttempt] = useState(0)
  const [failed, setFailed] = useState(false)
  const onError = useCallback(() => setFailed(true), [])
  return (
    <>
      <VideoPlayer key={attempt} source={source} title={title} duration={duration} playback={playback}
        subtitle={subtitle} onStreamError={onError} />
      {failed && (
        <div className="panel-actions">
          <p role="alert">Could not play the shared MP4. Check the connection and browser video format.</p>
          <button type="button" className="secondary" onClick={() => {
            setFailed(false)
            setAttempt((value) => value + 1)
            playback.refresh()
          }}>Retry video</button>
        </div>
      )}
    </>
  )
}

function TorrentPlayer({ id, title, duration, playback, subtitle }: {
  id: string
  title: string
  duration: number
  playback: ReturnType<typeof usePlayback>
  subtitle?: ActiveSubtitle
}) {
  const { status, error } = useTorrentStatus(id)
  const retry = useTorrentMediaRetry(id)
  const failure = error || retry.error
  const message = torrentMessage(status) || (retry.retrying ? 'Retrying the video stream…' : '')
  return (
    <>
      {message && <p role="status">{message}</p>}
      {failure && <p role="alert">{failure}</p>}
      {status?.stream_url && !failure && (
        <VideoPlayer
          key={retry.attempt}
          source={status.stream_url}
          title={title}
          duration={duration}
          playback={playback}
          subtitle={subtitle}
          onStreamError={retry.onError}
        />
      )}
    </>
  )
}

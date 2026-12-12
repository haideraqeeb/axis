import { useCallback, useEffect, useRef, useState } from 'react'
import { playhead } from './playback'
import type { ActiveSubtitle } from './RoomSubtitles'
import type { usePlayback } from './usePlayback'

function timeLabel(seconds: number): string {
  const whole = Math.floor(seconds)
  const minutes = Math.floor(whole / 60)
  const remainder = String(whole % 60).padStart(2, '0')
  if (minutes < 60) return `${minutes}:${remainder}`
  return `${Math.floor(minutes / 60)}:${String(minutes % 60).padStart(2, '0')}:${remainder}`
}

function showSubtitle(track: HTMLTrackElement | null) {
  if (track) track.track.mode = 'showing'
}

export function VideoPlayer({
  source, title, duration, playback, subtitle, onStreamError,
}: {
  source: File | string
  title: string
  duration: number
  playback: ReturnType<typeof usePlayback>
  subtitle?: ActiveSubtitle
  onStreamError?: (code: number) => void
}) {
  const { sample, pending, connection, send, refresh } = playback
  const player = useRef<HTMLDivElement>(null)
  const video = useRef<HTMLVideoElement>(null)
  const appliedRevision = useRef<number | undefined>(undefined)
  const blocked = useRef(false)
  const playAttempt = useRef<Promise<void> | null>(null)
  const optimisticPlay = useRef<number | null>(null)
  const waiting = useRef(false)
  const [buffering, setBuffering] = useState(false)
  const [needsGesture, setNeedsGesture] = useState(false)
  const [mediaError, setMediaError] = useState('')
  const [subtitleError, setSubtitleError] = useState('')
  const [mediaReady, setMediaReady] = useState(false)
  const [mediaTime, setMediaTime] = useState(0)
  const [draft, setDraft] = useState<number | null>(null)
  const [fullscreen, setFullscreen] = useState(false)
  const [fullscreenError, setFullscreenError] = useState('')

  useEffect(() => {
    const element = player.current
    function updateFullscreen() {
      setFullscreen(document.fullscreenElement === element)
    }
    document.addEventListener('fullscreenchange', updateFullscreen)
    return () => document.removeEventListener('fullscreenchange', updateFullscreen)
  }, [])

  async function toggleFullscreen() {
    const element = player.current
    if (!element) return
    setFullscreenError('')
    try {
      if (document.fullscreenElement === element) await document.exitFullscreen()
      else await element.requestFullscreen()
    } catch {
      setFullscreenError('This browser could not change fullscreen mode.')
    }
  }

  useEffect(() => {
    const element = video.current
    if (!element) return
    const url = typeof source === 'string' ? source : URL.createObjectURL(source)
    appliedRevision.current = undefined
    element.src = url
    return () => {
      playAttempt.current = null
      element.pause()
      element.removeAttribute('src')
      element.load()
      if (typeof source !== 'string') URL.revokeObjectURL(url)
    }
  }, [source])

  const tryPlay = useCallback((element: HTMLVideoElement) => {
    if (playAttempt.current || blocked.current) return
    const attempt = element.play()
    playAttempt.current = attempt
    void attempt.catch((error: unknown) => {
      if (video.current !== element || playAttempt.current !== attempt) return
      if (error instanceof DOMException && error.name === 'NotAllowedError') {
        blocked.current = true
        setNeedsGesture(true)
      } else if (!(error instanceof DOMException && error.name === 'AbortError')) {
        setMediaError('This browser could not play the chosen MP4.')
        onStreamError?.(element.error?.code ?? 4)
      }
    }).finally(() => {
      if (playAttempt.current === attempt) playAttempt.current = null
    })
  }, [onStreamError])

  const applySample = useCallback(() => {
    const element = video.current
    if (!element || !sample || element.readyState === 0 || mediaError) return

    if (!pending || (optimisticPlay.current !== null && sample.revision > optimisticPlay.current)) {
      optimisticPlay.current = null
    }
    if (optimisticPlay.current !== null && !sample.playing) return

    const position = playhead(sample, duration)
    const shouldPlay = sample.playing && position < duration
    if (!shouldPlay && !element.paused) element.pause()
    if (element.seeking) return

    const revisionChanged = appliedRevision.current !== sample.revision
    const tolerance = revisionChanged || !shouldPlay ? 0.05 : 0.5
    appliedRevision.current = sample.revision
    if (Math.abs(element.currentTime - position) > tolerance) {
      element.currentTime = Math.min(position, element.duration)
    }
    if (shouldPlay && !element.seeking && element.paused && element.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA) {
      tryPlay(element)
    }
  }, [duration, mediaError, pending, sample, tryPlay])

  useEffect(() => applySample(), [applySample])

  function onCanPlay() {
    if (waiting.current) {
      waiting.current = false
      refresh()
    }
    applySample()
  }

  function grantPlayback() {
    const element = video.current
    if (!element) return
    blocked.current = false
    setNeedsGesture(false)
    tryPlay(element)
  }

  function togglePlayback() {
    if (!sample || pending || connection !== 'connected') return
    if (sample.playing) {
      send({ action: 'pause' })
      return
    }
    const element = video.current
    if (element && playhead(sample, duration) >= duration) element.currentTime = 0
    optimisticPlay.current = sample.revision
    grantPlayback()
    send({ action: 'play' })
  }

  const ready = !!sample && mediaReady && !mediaError && connection === 'connected' && !pending
  const at = draft ?? Math.min(mediaTime, duration)

  return (
    <div className="video-player" ref={player}>
      <video
        className="room-video"
        ref={video}
        aria-label={title}
        playsInline
        preload="auto"
        onLoadedMetadata={() => {
          setMediaReady(true)
          applySample()
        }}
        onWaiting={() => {
          waiting.current = true
          setBuffering(true)
        }}
        onCanPlay={onCanPlay}
        onPlaying={() => setBuffering(false)}
        onSeeked={applySample}
        onTimeUpdate={(event) => setMediaTime(event.currentTarget.currentTime)}
        onError={(event) => {
          const error = event.currentTarget.error
          if (!error) return
          setMediaError('This browser could not play the chosen MP4.')
          onStreamError?.(error.code)
        }}
      >
        {subtitle && (
          <track key={subtitle.src} ref={showSubtitle} kind="subtitles" srcLang="und" default
            src={subtitle.src} label={subtitle.label}
            onLoad={() => setSubtitleError('')}
            onError={() => setSubtitleError(subtitle.src)} />
        )}
      </video>
      {mediaError && !onStreamError && <p role="alert">{mediaError}</p>}
      {subtitle && subtitleError === subtitle.src && <p role="alert">Could not load this subtitle track.</p>}
      {fullscreenError && <p role="alert">{fullscreenError}</p>}
      {buffering && sample?.playing && !needsGesture && <p role="status">Buffering… The player will catch up.</p>}
      {needsGesture && sample?.playing && (
        <div className="panel-actions">
          <button type="button" onClick={grantPlayback}>Enable playback</button>
          <p>Your browser needs a click before it can play.</p>
        </div>
      )}
      <form
        className="player-controls"
        onSubmit={(event) => {
          event.preventDefault()
          if (!ready || draft === null) return
          send({ action: 'seek', position: draft })
          setDraft(null)
        }}
      >
        <button type="button" disabled={!ready} onClick={togglePlayback}>{sample?.playing ? 'Pause' : 'Play'}</button>
        <label className="seek-control">
          <span>{timeLabel(at)} / {timeLabel(duration)}</span>
          <input
            type="range"
            aria-label="Playback position"
            aria-valuetext={timeLabel(at)}
            min={0}
            max={duration}
            step="any"
            value={at}
            disabled={!ready}
            onChange={(event) => setDraft(event.currentTarget.valueAsNumber)}
          />
        </label>
        <button type="submit" className="secondary" disabled={!ready || draft === null}>Seek</button>
        {document.fullscreenEnabled && (
          <button type="button" className="secondary" onClick={() => void toggleFullscreen()}>
            {fullscreen ? 'Exit fullscreen' : 'Fullscreen'}
          </button>
        )}
      </form>
    </div>
  )
}

import { useCallback, useEffect, useRef, useState } from 'react'
import { RoomRequestError } from './rooms'

export type TorrentStatus = {
  id: string
  state: 'metadata' | 'waiting_for_peers' | 'buffering' | 'ready' | 'unsupported' | 'error'
  peers: number
  known_peers?: number
  tracker_count?: number
  files: { index: number; path: string; size: number }[] | null
  stream_url: string | null
  error: string | null
  range_stalled: boolean
}

async function torrentRequest<T>(path: string, init: RequestInit = {}): Promise<T> {
  const timeout = AbortSignal.timeout(12000)
  const response = await fetch(`/api/torrents${path}`, {
    ...init,
    signal: init.signal ? AbortSignal.any([init.signal, timeout]) : timeout,
    cache: 'no-store',
  })
  if (response.status === 204) return undefined as T
  const payload = await response.json().catch(() => null)
  if (!response.ok || !payload) {
    throw new RoomRequestError(response.status, payload?.error ?? 'The local app could not read this torrent.')
  }
  return payload
}

const json = { 'Content-Type': 'application/json' }

export function prepareTorrent(source: string | File, signal: AbortSignal) {
  if (typeof source === 'string') {
    return torrentRequest<TorrentStatus>('', {
      method: 'POST', headers: json, body: JSON.stringify({ magnet: source.trim() }), signal,
    })
  }
  const body = new FormData()
  body.set('torrent', source)
  return torrentRequest<TorrentStatus>('', { method: 'POST', body, signal })
}

export function chooseTorrentFile(id: string, index: number) {
  return torrentRequest<TorrentStatus>(`/${id}/file`, {
    method: 'POST', headers: json, body: JSON.stringify({ index }),
  })
}

export function discardTorrent(id: string) {
  return torrentRequest<void>(`/${id}`, { method: 'DELETE', headers: json, body: '{}' }).catch(() => {})
}

function torrentStatus(id: string, signal: AbortSignal) {
  return torrentRequest<TorrentStatus>(`/${id}`, { signal })
}

export function useTorrentStatus(id: string, initial?: TorrentStatus) {
  const [status, setStatus] = useState(initial)
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function poll() {
      try {
        const next = await torrentStatus(id, controller.signal)
        if (controller.signal.aborted) return
        setStatus(next)
        setError('')
        if (next.state === 'unsupported' || next.state === 'error') return
      } catch (cause) {
        if (controller.signal.aborted) return
        if (cause instanceof RoomRequestError && cause.status === 404) {
          setError(cause.message)
          return
        }
      }
      timer = setTimeout(poll, 1000)
    }
    void poll()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [id])
  return { status, setStatus, error }
}

export function torrentMessage(status: TorrentStatus | undefined): string {
  switch (status?.state) {
    case 'error': return status.error ?? 'The torrent could not be opened.'
    case 'unsupported': return 'This torrent has no playable MP4 candidates.'
    case 'metadata': return 'Reading torrent metadata…'
    case 'waiting_for_peers': return 'Waiting for torrent peers…'
    case 'buffering': return 'Buffering from torrent peers…'
    default: return status ? '' : 'Opening the torrent on this laptop…'
  }
}

export function useTorrentMediaRetry(id: string) {
  const [attempt, setAttempt] = useState(0)
  const [error, setError] = useState('')
  const [retrying, setRetrying] = useState(false)
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])

  const onError = useCallback(async (code: number) => {
    if (pending.current) return
    const controller = new AbortController()
    pending.current = controller
    const status = await torrentStatus(id, controller.signal).catch(() => undefined)
    if (controller.signal.aborted) return
    if (status?.state === 'error') {
      setError(torrentMessage(status))
      pending.current = null
    } else if (code === 2 || status?.range_stalled) {
      setRetrying(true)
      const timer = setTimeout(() => {
        pending.current = null
        setAttempt((value) => value + 1)
        setRetrying(false)
      }, 2000)
      controller.signal.addEventListener('abort', () => clearTimeout(timer), { once: true })
    } else {
      setError('This browser could not play the selected MP4. Try a film encoded with H.264 and AAC.')
      pending.current = null
    }
  }, [id])

  return { attempt, error, retrying, onError }
}

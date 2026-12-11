import { useEffect, useRef, useState } from 'react'
import {
  isNewerSample, readPlayback, roomUnavailable,
  type PlaybackCommand, type PlayerTarget, type TimedSample,
} from './playback'

type Connection = 'connecting' | 'connected' | 'reconnecting' | 'closed'

export function usePlayback(target: PlayerTarget) {
  const [sample, setSample] = useState<TimedSample>()
  const [connection, setConnection] = useState<Connection>('connecting')
  const [pending, setPending] = useState(false)
  const [message, setMessage] = useState('')
  const controls = useRef<{
    refresh: () => void
    send: (command: PlaybackCommand) => void
  } | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    let latest: TimedSample | undefined
    let online = false
    let polling = false
    let sending = false
    let closed = false

    async function request(command?: PlaybackCommand) {
      const startedAt = performance.now()
      try {
        const next = await readPlayback(target, controller.signal, command)
        if (controller.signal.aborted || closed) return
        online = true
        setConnection('connected')
        if (!latest || isNewerSample(next, latest)) {
          latest = next
          setSample(next)
        }
      } catch (error) {
        if (controller.signal.aborted || closed) return
        if (roomUnavailable(error)) {
          closed = true
          setConnection('closed')
          setMessage(error instanceof Error ? error.message : 'This room has ended.')
        } else {
          if (command) setMessage('The command could not be confirmed. Check the current position and try again.')
          if (!latest || latest.receivedAt <= startedAt) {
            online = false
            setConnection('reconnecting')
          }
        }
      }
    }

    async function poll() {
      if (polling || closed || controller.signal.aborted) return
      clearTimeout(timer)
      polling = true
      await request()
      polling = false
      if (!controller.signal.aborted && !closed) timer = setTimeout(poll, 1000)
    }

    async function send(command: PlaybackCommand) {
      if (sending || !online || closed || controller.signal.aborted) return
      sending = true
      setPending(true)
      setMessage('')
      await request(command)
      sending = false
      if (!controller.signal.aborted) setPending(false)
    }

    function refresh() {
      if (document.visibilityState === 'visible') void poll()
    }

    controls.current = { refresh, send: (command) => void send(command) }
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', refresh)
    void poll()
    return () => {
      controller.abort()
      clearTimeout(timer)
      window.removeEventListener('focus', refresh)
      document.removeEventListener('visibilitychange', refresh)
      controls.current = null
    }
  }, [target])

  return {
    sample, connection, pending, message,
    refresh: () => controls.current?.refresh(),
    send: (command: PlaybackCommand) => controls.current?.send(command),
  }
}

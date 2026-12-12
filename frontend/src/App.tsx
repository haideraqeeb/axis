import { useEffect, useState, useSyncExternalStore } from 'react'
import { HomeScreen } from './HomeScreen'
import type { RoomFile } from './localVideo'
import { rememberPlayer, restoredPlayer, type PlayerTarget } from './playback'
import { PlayerScreen } from './PlayerScreen'
import { HostScreen, JoinScreen } from './RoomScreens'
import { roomSources } from './rooms'
import { NetworkScreen } from './screens'
import { quitLocalApp, readLocalStatus, startNetworkSetup, type LocalStatus } from './status'

const screens = [
  { id: 'home', label: 'Home' },
  { id: 'host', label: 'Host a room' },
  { id: 'join', label: 'Join a room' },
  { id: 'player', label: 'Player' },
  { id: 'network', label: 'Network setup' },
] as const

function subscribeToHash(listener: () => void) {
  window.addEventListener('hashchange', listener)
  return () => window.removeEventListener('hashchange', listener)
}

function currentHash() {
  return window.location.hash.slice(1)
}

export function App() {
  const hash = useSyncExternalStore(subscribeToHash, currentHash)
  const incoming = new URLSearchParams(hash).get('join') ?? ''
  const hostSource = roomSources.find(({ id }) => hash === `host/${id}`)?.id
  const screen = incoming ? 'join' : hostSource ? 'host' : screens.find(({ id }) => id === hash)?.id ?? 'home'
  const [status, setStatus] = useState<LocalStatus>({ kind: 'checking' })
  const [statusCheck, setStatusCheck] = useState(0)
  const [starting, setStarting] = useState(false)
  const [quitState, setQuitState] = useState<'running' | 'quitting' | 'quit' | 'error'>('running')
  const [player, setPlayer] = useState(restoredPlayer)
  const [roomFile, setRoomFile] = useState<RoomFile | null>(null)
  const onNetworkScreen = screen === 'network'
  const connected = status.kind === 'ready' && status.network.state === 'connected'

  useEffect(() => {
    window.scrollTo(0, 0)
  }, [hash])

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined

    async function refreshStatus() {
      const next = await readLocalStatus(controller.signal).catch(
        (): LocalStatus => ({ kind: 'unavailable' }),
      )
      if (controller.signal.aborted) return
      setStatus(next)

      if (next.kind === 'ready') {
        const { state } = next.network
        if (state !== 'disconnected' && state !== 'error') {
          timer = setTimeout(refreshStatus, state === 'connected' ? 5000 : 1000)
        }
      }
    }

    void refreshStatus()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [statusCheck, onNetworkScreen])

  function checkStatus() {
    setStatus({ kind: 'checking' })
    setStatusCheck((check) => check + 1)
  }

  async function connect() {
    setStarting(true)
    try {
      await startNetworkSetup()
      checkStatus()
    } catch {
      setStatus({ kind: 'unavailable' })
    } finally {
      setStarting(false)
    }
  }

  async function quit() {
    setQuitState('quitting')
    try {
      await quitLocalApp()
      setQuitState('quit')
    } catch {
      setQuitState('error')
    }
  }

  function openPlayer(target: PlayerTarget) {
    rememberPlayer(target)
    setPlayer(target)
    window.location.hash = 'player'
  }

  function closeRoom(roomId: string) {
    setRoomFile((current) => current?.roomId === roomId ? null : current)
    if (player?.role === 'host' && player.roomId === roomId) {
      rememberPlayer(null)
      setPlayer(null)
    }
  }

  const networkState = status.kind === 'ready' ? status.network.state : status.kind
  const networkLabel = {
    checking: 'Checking network',
    unavailable: 'Local app unreachable',
    connected: 'Connected',
    disconnected: 'Disconnected',
    connecting: 'Connecting…',
    waiting_for_sign_in: 'Sign-in needed',
    waiting_for_approval: 'Approval pending',
    error: 'Connection failed',
  }[networkState]

  return (
    <div className="app">
      <header className="masthead">
        <a className="brand" href="#home">
          <span className="brand-mark" aria-hidden="true" />
          Watch Party
        </a>
        {quitState !== 'quit' && (
          <nav className="screen-nav" aria-label="Watch Party">
            {screens.map(({ id, label }) => (
              <a key={id} href={`#${id === 'host' && hostSource ? hash : id}`} aria-current={screen === id ? 'page' : undefined}>
                {label}
              </a>
            ))}
          </nav>
        )}
        <div className="app-controls">
          {quitState === 'quit' || quitState === 'error' ? (
            <span className="status" role="status" data-state={quitState}>
              {quitState === 'quit' ? 'Watch Party has quit' : 'Could not quit Watch Party'}
            </span>
          ) : (
            <span className="status" role="status" data-state={networkState}>{networkLabel}</span>
          )}
          {status.kind === 'ready' && status.canQuit && quitState !== 'quit' && (
            <button className="secondary" type="button" onClick={quit} disabled={quitState === 'quitting'}>
              {quitState === 'quitting' ? 'Quitting…' : 'Quit app'}
            </button>
          )}
        </div>
      </header>

      {quitState !== 'quit' && <main className={screen === 'home' ? 'home' : 'workspace'}>
        {screen === 'home' && <HomeScreen player={player} onOpenPlayer={openPlayer} />}
        {screen === 'host' && (
          <HostScreen key={hostSource ?? 'host'} initialSource={hostSource} connected={connected}
            onOpenPlayer={openPlayer} onFile={setRoomFile} onRoomEnded={closeRoom} />
        )}
        {screen === 'join' && (
          <JoinScreen key={incoming} connected={connected} incoming={incoming} onOpenPlayer={openPlayer} />
        )}
        {onNetworkScreen && (
          <NetworkScreen status={status} starting={starting} onConnect={connect} onCheckStatus={checkStatus} />
        )}
        {screen === 'player' && (
          <PlayerScreen key={player ? `${player.role}:${player.roomId}` : 'empty'} target={player} roomFile={roomFile} onFile={setRoomFile} />
        )}
      </main>}
    </div>
  )
}

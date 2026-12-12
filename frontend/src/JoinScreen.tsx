import { useEffect, useState, type FormEvent } from 'react'
import { parseRoomInvite, privateSetupInvite } from './invites'
import type { PlayerTarget } from './playback'
import {
  joinRoom, rememberInvite, rememberedInvite, reserveSeat, RoomRequestError, savedReservation,
  type Reservation, type Room,
} from './rooms'
import { ConnectionFeedback } from './screens'
import { canConnect, isConnected, type ConnectionSetup } from './status'

type JoinResult =
  | { attempt: Reservation; room: Room }
  | { attempt: Reservation; error: string; cannotReachHost: boolean }

function restoreAttempt(input: string) {
  const invite = parseRoomInvite(input)
  return invite ? savedReservation(invite.code) : null
}

export function JoinScreen({ connection, incoming, lastPlayer, onOpenPlayer }: {
  connection: ConnectionSetup
  incoming: string
  lastPlayer: PlayerTarget | null
  onOpenPlayer: (target: PlayerTarget) => void
}) {
  const [input, setInput] = useState(() => incoming || rememberedInvite())
  const [attempt, setAttempt] = useState(() => restoreAttempt(input))
  const [openWhenJoined, setOpenWhenJoined] = useState(
    () => !!incoming || lastPlayer?.role !== 'guest' || lastPlayer.reservation.invite !== attempt?.invite,
  )
  const [openedSetupInvite, setOpenedSetupInvite] = useState<string>()
  const [result, setResult] = useState<JoinResult>()
  const [error, setError] = useState('')
  const invite = parseRoomInvite(input)
  const pastedSetupInvite = !invite && privateSetupInvite(input)
  const connected = isConnected(connection.status)
  const readyToJoin = connected && !connection.starting
  const mayConnect = canConnect(connection)
  const network = connection.status.kind === 'ready' ? connection.status.network : undefined
  const current = result?.attempt === attempt ? result : undefined
  const joining = readyToJoin && attempt !== null && current === undefined
  const joinError = current && 'error' in current ? current : undefined
  const room = current && 'room' in current ? current.room : undefined
  const joinedTarget = room && attempt ? { role: 'guest' as const, roomId: room.id, reservation: attempt } : null
  const differentNetwork = connected && invite?.network && network?.tailnet && invite.network !== network.tailnet
  const showInvitationHelp = invite && (!connected || differentNetwork || joinError?.cannotReachHost)
  const acceptSetupFirst = !!(showInvitationHelp && invite.setup && invite.setup !== openedSetupInvite && !attempt)
  const waitingForConnection = attempt !== null && !connected && !mayConnect

  useEffect(() => {
    if (incoming && parseRoomInvite(incoming)) rememberInvite(incoming)
  }, [incoming])

  useEffect(() => {
    if (!attempt || !readyToJoin) return
    const controller = new AbortController()
    async function claim(reservation: Reservation) {
      try {
        const room = await joinRoom(reservation, controller.signal)
        if (controller.signal.aborted) return
        setResult({ attempt: reservation, room })
        if (openWhenJoined && (room.source.local_video || room.torrent_session)) {
          onOpenPlayer({ role: 'guest', roomId: room.id, reservation })
        }
      } catch (cause) {
        if (controller.signal.aborted) return
        const cannotReachHost = cause instanceof RoomRequestError && cause.status === 502
        const message = cannotReachHost
          ? 'Couldn’t reach your host. Ask them to keep Watch Party open and check that you joined their private network.'
          : cause instanceof Error ? cause.message : 'Couldn’t join the room. Try again.'
        setResult({ attempt: reservation, error: message, cannotReachHost })
      }
    }
    void claim(attempt)
    return () => controller.abort()
  }, [attempt, readyToJoin, openWhenJoined, onOpenPlayer])

  function rememberSeat() {
    if (!invite) {
      setError('Paste the Watch Party room invitation from your host.')
      return false
    }
    setError('')
    try {
      const reservation = reserveSeat(invite.code)
      rememberInvite(input.trim())
      setOpenWhenJoined(true)
      setAttempt(reservation)
      return true
    } catch {
      setError('Allow this site to save your seat in this tab, or open the invitation in another browser.')
      return false
    }
  }

  function join(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!connected && !mayConnect && !network?.setup_available && invite) return
    if (rememberSeat() && mayConnect) connection.connect()
  }

  return (
    <section className="screen" aria-labelledby="join-title">
      <header className="screen-header">
        <h1 id="join-title">Join a room</h1>
        <p>{incoming && invite ? 'Your host’s invite is ready.' : 'Open or paste the Watch Party invitation from your host.'}</p>
      </header>
      {room ? (
        <div className="panel">
          <div className="network-line">
            <h2 className="room-title">{room.source.title}</h2>
            <span className="status" data-state="ready" role="status">You’re in the room</span>
          </div>
          {joinedTarget && (room.source.local_video || room.torrent_session) ? (
            <div className="panel-actions">
              <button type="button" onClick={() => onOpenPlayer(joinedTarget)}>Open player</button>
            </div>
          ) : <p>Ask your host to start a room with a playable video.</p>}
        </div>
      ) : (
        <form className="panel" onSubmit={join}>
          <div className="field" hidden={!!incoming && !!invite && !joinError}>
            <label htmlFor="room-invite">Room invitation</label>
            <input id="room-invite" spellCheck={false} autoComplete="off" placeholder="Paste the invitation here"
              disabled={joining} value={input} maxLength={4096}
              onChange={(event) => {
                setInput(event.target.value)
                setError('')
                setAttempt(null)
              }} />
          </div>
          {pastedSetupInvite && (
            <div className="setup-step">
              <p>This link sets up your private connection. Accept it first, then paste the Watch Party room invitation.</p>
              <a className="button secondary" href={pastedSetupInvite} target="_blank" rel="noreferrer">Accept setup invite</a>
            </div>
          )}
          {connected && joinError && <p role="alert">{joinError.error}</p>}
          {showInvitationHelp && (
            <div className="setup-step">
              {invite.setup ? (
                <>
                  <h2>First time with this host?</h2>
                  <p>Accept their Tailscale invitation first. Use your own account, then come back here.</p>
                  <a className={acceptSetupFirst ? 'button' : 'button secondary'} href={invite.setup}
                    target="_blank" rel="noreferrer" onClick={() => setOpenedSetupInvite(invite.setup)}>Accept setup invite</a>
                </>
              ) : (
                <p>First time with this host? Accept the Tailscale invitation they sent you before connecting here.</p>
              )}
              {invite.network && <p>If Tailscale asks which network to join, choose <strong>{invite.network}</strong>.</p>}
              {(differentNetwork || joinError?.cannotReachHost) && network?.tailnet && (
                <p>This computer is connected to <strong>{network.tailnet}</strong>.</p>
              )}
            </div>
          )}
          {invite && (!connected || connection.starting || connection.error) && (
            <ConnectionFeedback connection={connection} role="guest" />
          )}
          {error && <p role="alert">{error}</p>}
          <div className="panel-actions">
            <button type="submit" className={acceptSetupFirst ? 'secondary' : undefined}
              disabled={connection.starting || joining || waitingForConnection || (!!invite && !connected && !network?.setup_available)}>
              {joining ? 'Joining…' : waitingForConnection ? 'Waiting for connection…' :
                connected ? (joinError ? 'Try joining again' : 'Join room') : mayConnect ? 'Connect and join' : 'Join when connected'}
            </button>
            {connected && (differentNetwork || joinError?.cannotReachHost) && network?.can_switch_network && (
              <button className="secondary" type="button" disabled={connection.starting || joining}
                onClick={() => {
                  if (rememberSeat()) connection.switchNetwork()
                }}>Switch private network</button>
            )}
          </div>
        </form>
      )}
    </section>
  )
}

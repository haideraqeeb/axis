import { currentRoom, joinRoom, RoomRequestError, roomRequest, savedReservation, type Reservation } from './rooms'

export type PlayerTarget =
  | { role: 'host'; roomId: string }
  | { role: 'guest'; roomId: string; reservation: Reservation }

export type PlaybackCommand =
  | { action: 'play' | 'pause' }
  | { action: 'seek'; position: number }
  | { action: 'subtitle'; track_id: string | null }

export type SubtitleState = {
  revision: number
  selected: string | null
  tracks: { id: string; label: string }[]
}

export type PlaybackSample = {
  revision: number
  position: number
  playing: boolean
  sampled_at: number
  subtitles?: SubtitleState
}

export type TimedSample = PlaybackSample & { receivedAt: number; halfRtt: number }

const playerKey = 'watch-party.player.v1'

export function restoredPlayer(): PlayerTarget | null {
  try {
    const target = JSON.parse(sessionStorage.getItem(playerKey) ?? 'null')
    if (!target || typeof target.roomId !== 'string') return null
    const roomId = target.roomId
    if (target.role === 'host') return { role: 'host', roomId }
    if (target.role === 'guest' && typeof target.invite === 'string') {
      const reservation = savedReservation(target.invite)
      if (reservation) return { role: 'guest', roomId, reservation }
    }
  } catch {
    // Playback still works for the current view when storage is unavailable.
  }
  return null
}

export function rememberPlayer(target: PlayerTarget | null) {
  try {
    if (!target) sessionStorage.removeItem(playerKey)
    else sessionStorage.setItem(playerKey, JSON.stringify({
      role: target.role,
      roomId: target.roomId,
      invite: target.role === 'guest' ? target.reservation.invite : undefined,
    }))
  } catch {
    // The current player can continue without a saved reference.
  }
}

export async function restoreRoom(target: PlayerTarget, signal: AbortSignal) {
  const room = target.role === 'host'
    ? await currentRoom(signal)
    : await joinRoom(target.reservation, signal)
  if (room?.id !== target.roomId) throw new RoomRequestError(404, 'This room has ended.')
  return room
}

export async function readPlayback(target: PlayerTarget, signal: AbortSignal, command?: PlaybackCommand): Promise<TimedSample> {
  const startedAt = performance.now()
  const { playback } = target.role === 'host'
    ? await roomRequest<{ playback: PlaybackSample }>(
      `current/${encodeURIComponent(target.roomId)}/playback`, signal, command ? 'POST' : 'GET',
      command && { command },
    )
    : await roomRequest<{ playback: PlaybackSample }>('playback', signal, 'POST', {
      ...target.reservation, room_id: target.roomId, ...(command && { command }),
    })
  const receivedAt = performance.now()
  return { ...playback, receivedAt, halfRtt: (receivedAt - startedAt) / 2 }
}

export function isNewerSample(sample: PlaybackSample, previous: PlaybackSample) {
  if (sample.revision !== previous.revision) return sample.revision > previous.revision
  const revision = sample.subtitles?.revision ?? 0
  const previousRevision = previous.subtitles?.revision ?? 0
  if (revision !== previousRevision) return revision > previousRevision
  return sample.sampled_at > previous.sampled_at
}

export function playhead(sample: TimedSample, duration: number, now = performance.now()) {
  const elapsed = sample.playing ? (now - sample.receivedAt + sample.halfRtt) / 1000 : 0
  return Math.min(duration, sample.position + elapsed)
}

export function roomUnavailable(error: unknown): boolean {
  return error instanceof RoomRequestError && [403, 404, 409].includes(error.status)
}

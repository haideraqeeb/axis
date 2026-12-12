export type SourceKind = 'magnet' | 'torrent' | 'video'
export const roomSources = [
  { id: 'video', label: 'Local video' },
  { id: 'magnet', label: 'Magnet link' },
  { id: 'torrent', label: 'Torrent file' },
] as const

export type LocalVideo = { sha256: string; duration: number }
export type VideoSource = { kind: 'video'; name: string; local_video: LocalVideo }

export type Room = {
  id: string
  source: {
    kind: SourceKind
    title: string
    local_video?: LocalVideo
    shared_video?: boolean
    torrent_video?: { duration: number }
  }
  torrent_session?: string
  guest_joined: boolean
}

export type HostedRoom = Room & { invite: string | null }
export type Reservation = { invite: string; guest: string }

export class RoomRequestError extends Error {
  constructor(readonly status: number, message: string) {
    super(message)
  }
}

export async function roomRequest<T>(
  path: string,
  signal: AbortSignal | undefined,
  method = 'GET',
  body?: object,
): Promise<T> {
  const timeout = AbortSignal.timeout(12000)
  const response = await fetch(`/api/rooms/${path}`, {
    method,
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    cache: 'no-store',
    headers: body && { 'Content-Type': 'application/json' },
    body: body && JSON.stringify(body),
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok || !payload) {
    throw new RoomRequestError(response.status, payload?.error ?? 'The local app could not complete this room request.')
  }
  return payload
}

export function currentRoom(signal: AbortSignal) {
  return roomRequest<{ room: HostedRoom | null }>('current', signal).then(({ room }) => room)
}

export function createRoom(selection: { source: VideoSource } | { torrent_session: string; duration: number }) {
  return roomRequest<{ room: HostedRoom }>('current', undefined, 'POST', selection).then(({ room }) => room)
}

export function createSharedRoom(
  file: File, duration: number, signal: AbortSignal, onProgress: (percent: number) => void,
): Promise<HostedRoom> {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted()
    const upload = new XMLHttpRequest()
    const cancel = () => upload.abort()
    upload.open('POST', '/api/rooms/current/video')
    upload.responseType = 'json'
    upload.setRequestHeader('Content-Type', 'video/mp4')
    upload.setRequestHeader('X-Watch-Party-Filename', encodeURIComponent(file.name))
    upload.setRequestHeader('X-Watch-Party-Duration', String(duration))
    upload.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.min(100, Math.floor(event.loaded / event.total * 100)))
    }
    upload.onload = () => {
      if (upload.status === 201 && upload.response?.room) {
        resolve(upload.response.room)
      } else {
        reject(new RoomRequestError(upload.status, upload.response?.error ?? 'The local app could not copy the MP4.'))
      }
    }
    upload.onerror = () => reject(new Error('The connection to the local app was interrupted.'))
    upload.onabort = () => reject(signal.reason ?? new DOMException('Upload canceled', 'AbortError'))
    upload.onloadend = () => signal.removeEventListener('abort', cancel)
    signal.addEventListener('abort', cancel, { once: true })
    upload.send(file)
  })
}

export function endRoom(id: string) {
  return roomRequest<{ room: null }>('current', undefined, 'DELETE', { id }).then(({ room }) => room)
}

export function joinRoom(reservation: Reservation, signal: AbortSignal) {
  return roomRequest<{ room: Room }>('join', signal, 'POST', reservation).then(({ room }) => room)
}

export function inviteCode(input: string) {
  const value = input.trim()
  if (value.startsWith('wp1.')) return value
  try {
    return new URLSearchParams(new URL(value).hash.slice(1)).get('join') ?? ''
  } catch {
    return ''
  }
}

const inviteKey = 'watch-party.invite.v1'
const reservationKey = 'watch-party.guest.v1.'

export function rememberedInvite(): string {
  try {
    return sessionStorage.getItem(inviteKey) ?? ''
  } catch {
    return ''
  }
}

export function rememberInvite(invite: string) {
  try {
    sessionStorage.setItem(inviteKey, invite)
  } catch {
    // Opening the link can still prefill the form without browser storage.
  }
}

export function savedReservation(invite: string): Reservation | null {
  try {
    const guest = sessionStorage.getItem(reservationKey + invite)
    if (guest && /^[0-9a-f]{64}$/.test(guest)) return { invite, guest }
  } catch {
    // Joining reports when this browser cannot save a new credential.
  }
  return null
}

export function reserveSeat(invite: string): Reservation {
  const saved = savedReservation(invite)
  if (saved) {
    sessionStorage.setItem(inviteKey, invite)
    return saved
  }
  const random = crypto.getRandomValues(new Uint8Array(32))
  const guest = Array.from(random, (byte) => byte.toString(16).padStart(2, '0')).join('')
  sessionStorage.setItem(reservationKey + invite, guest)
  sessionStorage.setItem(inviteKey, invite)
  return { invite, guest }
}

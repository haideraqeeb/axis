type RoomInvite = { code: string; setup?: string; network?: string }

const roomInvitePattern = /^wp1\.[\da-f:.]+\.[A-Za-z0-9_-]{32}$/i
const tailscaleInviteHosts = new Set(['login.tailscale.com', 'console.tailscale.com'])

export function privateSetupInvite(input: string): string | undefined {
  if (input.length > 2048) return
  try {
    const url = new URL(input.trim())
    if (url.protocol === 'https:' && tailscaleInviteHosts.has(url.host) &&
      !url.username && !url.password && /^\/(?:admin\/)?(?:user-)?invites?(?:\/|$)/.test(url.pathname)) {
      return url.href
    }
  } catch {
    // A pasted value may be incomplete or come from another app.
  }
}

export function parseRoomInvite(input: string): RoomInvite | null {
  const value = input.trim()
  if (value.length > 4096) return null
  if (value.startsWith('wp1.')) return roomInvitePattern.test(value) && value.length <= 128 ? { code: value } : null

  try {
    const hash = value.startsWith('#') ? value : new URL(value).hash
    const parameters = new URLSearchParams(hash.slice(1))
    const code = parameters.get('join')
    if (!code || code.length > 128 || !roomInvitePattern.test(code)) return null
    const network = parameters.get('network')?.trim()
    return {
      code,
      setup: privateSetupInvite(parameters.get('setup') ?? ''),
      network: network && network.length <= 253 ? network : undefined,
    }
  } catch {
    return null
  }
}

export function roomInviteLink(code: string, setup?: string, network?: string) {
  const parameters = new URLSearchParams({ join: code })
  if (setup) parameters.set('setup', setup)
  if (network) parameters.set('network', network)
  return 'http://127.0.0.1:5000/#' + parameters
}

export type NetworkStatus = {
  provider: 'tailscale'
  state: 'disconnected' | 'connecting' | 'waiting_for_sign_in' | 'waiting_for_approval' | 'connected' | 'error'
  setup_available: boolean
  can_switch_network?: boolean
  auth_url?: string
  tailnet?: string
  message?: string
}

export type LocalStatus =
  | { kind: 'checking' }
  | { kind: 'unavailable' }
  | { kind: 'ready'; network: NetworkStatus; canQuit: boolean }

export type ConnectionSetup = {
  status: LocalStatus
  starting: boolean
  error: string
  connect: () => void
  switchNetwork: () => void
}

export function isConnected(status: LocalStatus) {
  return status.kind === 'ready' && status.network.state === 'connected'
}

export function canConnect({ status, starting }: ConnectionSetup) {
  if (starting || status.kind !== 'ready' || !status.network.setup_available) return false
  return status.network.state === 'disconnected' || status.network.state === 'error'
}

export async function readLocalStatus(signal: AbortSignal): Promise<LocalStatus> {
  const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(5000)])
  const [health, network] = await Promise.all([
    fetch('/api/health', { signal: requestSignal, cache: 'no-store' }),
    fetch('/api/network', { signal: requestSignal, cache: 'no-store' }),
  ])

  if (!health.ok || !network.ok) return { kind: 'unavailable' }

  const [healthData, networkData] = await Promise.all([health.json(), network.json()])
  if (healthData?.status !== 'ok' || networkData?.provider !== 'tailscale') {
    return { kind: 'unavailable' }
  }

  return { kind: 'ready', network: networkData, canQuit: healthData.can_quit === true }
}

export async function startNetworkSetup(action: 'connect' | 'switch'): Promise<NetworkStatus> {
  const response = await fetch('/api/network/' + action, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: '{}',
    signal: AbortSignal.timeout(5000),
  })
  if (!response.ok) {
    const result = await response.json().catch(() => null)
    throw new Error(result?.error ?? 'Could not start setup. Try again.')
  }
  return response.json()
}

export async function quitLocalApp() {
  const response = await fetch('/api/app/quit', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: '{}',
    signal: AbortSignal.timeout(5000),
  })
  if (!response.ok) throw new Error('Could not quit Watch Party')
}

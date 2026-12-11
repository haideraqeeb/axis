import type { LocalStatus } from './status'

export function NetworkScreen({
  status,
  starting,
  onConnect,
  onCheckStatus,
}: {
  status: LocalStatus
  starting: boolean
  onConnect: () => void
  onCheckStatus: () => void
}) {
  const network = status.kind === 'ready' ? status.network : undefined
  const networkLabel = network
    ? {
        disconnected: 'Disconnected',
        connecting: 'Connecting…',
        waiting_for_sign_in: 'Waiting for sign-in',
        waiting_for_approval: 'Waiting for device approval',
        connected: 'Connected',
        error: 'Connection failed',
      }[network.state]
    : status.kind === 'checking' ? 'Checking…' : 'Status unavailable'
  const canStart = network?.setup_available && (
    network.state === 'disconnected' || network.state === 'error'
  )

  return (
    <section className="screen" aria-labelledby="network-title">
      <header className="screen-header">
        <h1 id="network-title">Network setup</h1>
        <p>Connect both laptops privately with Tailscale.</p>
      </header>
      <div className="panel">
        <div className="network-line">
          <div>
            <h2>Tailscale</h2>
            <p>Private connection</p>
          </div>
          <span className="status" role="status" data-state={network?.state ?? status.kind}>
            {networkLabel}
          </span>
        </div>
        {network?.tailnet && <p>Tailnet <strong>{network.tailnet}</strong></p>}
        {network?.setup_available === false && (
          <p>Build the bundled Watch Party helper using the README, then check status.</p>
        )}
        {network?.message && <p role="alert">{network.message}</p>}
        {network?.state === 'waiting_for_sign_in' && (
          <p>Finish signing in on Tailscale’s website, then return here.</p>
        )}
        {network?.state === 'waiting_for_approval' && (
          <p>The tailnet owner can approve this device in the Tailscale admin console.</p>
        )}
        <div className="panel-actions">
          {canStart && (
            <button type="button" disabled={starting} onClick={onConnect}>
              {network.state === 'error' ? 'Try again' : 'Connect with Tailscale'}
            </button>
          )}
          {network?.auth_url && (
            <a className="sign-in-link" href={network.auth_url} target="_blank" rel="noreferrer">
              Open Tailscale sign-in
            </a>
          )}
          <button
            type="button"
            className="secondary"
            disabled={starting || status.kind === 'checking'}
            onClick={onCheckStatus}
          >
            Check status
          </button>
        </div>
      </div>
      <div className="network-help">
        <h2>Connect to the same tailnet</h2>
        <p>If you’re hosting, sign in and invite your partner as a member from <a href="https://login.tailscale.com/admin/users" target="_blank" rel="noreferrer">Tailscale Users</a>.</p>
        <p>If you’re joining, accept that invitation before connecting here. Use your own account and choose the host’s tailnet when Tailscale asks.</p>
      </div>
    </section>
  )
}


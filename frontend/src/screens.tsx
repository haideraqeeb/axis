import { canConnect, isConnected, type ConnectionSetup } from './status'

const machinesPage = 'https://console.tailscale.com/admin/machines'

export function ConnectionFeedback({ connection, role }: {
  connection: ConnectionSetup
  role: 'host' | 'guest' | 'settings'
}) {
  const { status, starting, error } = connection
  if (starting) return <p role="status">Starting your private connection…</p>
  if (status.kind === 'checking') return <p role="status">Checking the connection…</p>
  if (status.kind === 'unavailable') {
    return <p role="alert">Open Watch Party on this computer and leave it running. This page will reconnect automatically.</p>
  }

  const { network } = status
  if (!network.setup_available) {
    return <p role="alert">Open the packaged Watch Party app. It includes everything you need to connect.</p>
  }

  switch (network.state) {
    case 'waiting_for_sign_in':
      return (
        <div className="setup-step">
          <p role="status">Finish signing in on the Tailscale page, then come back here.</p>
          <a className="button" href={network.auth_url} target="_blank" rel="noreferrer">Open Tailscale sign-in</a>
        </div>
      )
    case 'waiting_for_approval':
      return (
        <div className="setup-step">
          <p role="status">This computer needs approval before it can connect.</p>
          {role === 'guest' ? (
            <p>Ask your host to approve your Watch Party device in Tailscale. You can leave this page open.</p>
          ) : (
            <a className="button" href={machinesPage} target="_blank" rel="noreferrer">Open device approvals</a>
          )}
        </div>
      )
    case 'connecting':
      return <p role="status">Connecting… This page will update when you’re ready.</p>
    case 'error':
      return <p role="alert">{error || network.message || 'The connection failed. Try again.'}</p>
    default:
      return error ? <p role="alert">{error}</p> : null
  }
}

export function ConnectionPanel({ connection, role }: {
  connection: ConnectionSetup
  role: 'host' | 'settings'
}) {
  const connected = isConnected(connection.status)
  const network = connection.status.kind === 'ready' ? connection.status.network : undefined
  return (
    <div className="panel">
      {connected ? (
        <>
          <div className="setup-step">
            <span className="status" role="status" data-state="connected">Connected</span>
            {network?.tailnet && <p>Private network <strong>{network.tailnet}</strong></p>}
          </div>
          <ConnectionFeedback connection={connection} role={role} />
          {network?.can_switch_network && (
            <div className="panel-actions">
              <button className="secondary" type="button" disabled={connection.starting} onClick={connection.switchNetwork}>
                Switch private network
              </button>
            </div>
          )}
        </>
      ) : (
        <>
          <div>
            <h2>Connect this computer</h2>
            <p>Watch Party uses Tailscale to connect you privately. Sign in once on this computer.</p>
          </div>
          <ConnectionFeedback connection={connection} role={role} />
          {canConnect(connection) && (
            <div className="panel-actions">
              <button type="button" onClick={connection.connect}>{network?.state === 'error' || connection.error ? 'Try again' : 'Start setup'}</button>
            </div>
          )}
        </>
      )}
    </div>
  )
}

export function NetworkScreen({ connection }: { connection: ConnectionSetup }) {
  return (
    <section className="screen" aria-labelledby="network-title">
      <header className="screen-header">
        <h1 id="network-title">Network setup</h1>
        <p>Check the private connection for this computer.</p>
      </header>
      <ConnectionPanel connection={connection} role="settings" />
      <div className="network-help">
        <h2>Ready to watch?</h2>
        <div className="resume-actions">
          <a className="button secondary" href="#host">Host a room</a>
          <a className="button secondary" href="#join">Join a room</a>
        </div>
      </div>
    </section>
  )
}

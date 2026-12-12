import { useRef, useState } from 'react'
import { privateSetupInvite, roomInviteLink } from './invites'

export function InviteGuest({ code, network, joined }: {
  code: string
  network?: string
  joined: boolean
}) {
  const [setupInput, setSetupInput] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const linkField = useRef<HTMLInputElement>(null)
  const setup = joined ? undefined : privateSetupInvite(setupInput)
  const invite = roomInviteLink(code, setup, setup ? network : undefined)

  async function copy() {
    if (!joined && setupInput.trim() && !setup) {
      setError('Paste the invite link copied from Tailscale, or clear this field to copy just the room invite.')
      return
    }

    try {
      await navigator.clipboard.writeText(invite)
      setNotice('Copied. Send the invitation to your guest.')
    } catch {
      linkField.current?.focus()
      linkField.current?.select()
      setNotice('The link is selected. Copy it and send it to your guest.')
    }
  }

  return (
    <div className="invite-guest">
      {!joined && (
        <details className="setup-details">
          <summary>First time watching with this guest?</summary>
          <div className="setup-step">
            <p>Include a one-time setup invitation so your guest gets both steps in one link.</p>
            <ol>
              <li>Open Tailscale and choose <strong>Invite external users</strong>.</li>
              <li>Choose <strong>Copy invite link</strong>, select <strong>Member</strong>, then choose <strong>Generate &amp; copy invite link</strong>.</li>
              <li>Paste that link below, then copy your room invite.</li>
            </ol>
            <a className="button secondary" href="https://console.tailscale.com/admin/users" target="_blank" rel="noreferrer">Open Tailscale Users</a>
            <div className="field">
              <label htmlFor="private-setup-invite">One-time Tailscale invitation</label>
              <input id="private-setup-invite" type="url" autoComplete="off" spellCheck={false}
                placeholder="Paste the link from Tailscale" value={setupInput}
                aria-invalid={error ? true : undefined} aria-describedby={error ? 'setup-invite-error' : undefined}
                onChange={(event) => {
                  setSetupInput(event.target.value)
                  setError('')
                  setNotice('')
                }} />
              {error && <p id="setup-invite-error" role="alert">{error}</p>}
            </div>
          </div>
        </details>
      )}
      <div className="field">
        <label htmlFor="share-invite">Room invitation</label>
        <input id="share-invite" ref={linkField} readOnly value={invite} onFocus={(event) => event.currentTarget.select()} />
        <p>Your guest can open the link with Watch Party running, or paste it into <strong>Join a room</strong>.</p>
      </div>
      <div className="invite-actions">
        <button type="button" onClick={() => void copy()}>{setup ? 'Copy invite with setup' : 'Copy room invite'}</button>
        {notice && <p role="status">{notice}</p>}
      </div>
    </div>
  )
}

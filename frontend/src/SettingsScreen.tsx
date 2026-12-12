import { useEffect, useState, type FormEvent } from 'react'
import { requestSubdlSettings } from './subdlSettings'

export function SettingsScreen() {
  const [configured, setConfigured] = useState<boolean>()
  const [key, setKey] = useState('')
  const [busy, setBusy] = useState(true)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    const controller = new AbortController()
    async function load() {
      try {
        const state = await requestSubdlSettings(controller.signal)
        if (!controller.signal.aborted) setConfigured(state.configured)
      } catch (cause) {
        if (!controller.signal.aborted) {
          setError(cause instanceof Error ? cause.message : 'Could not load SubDL settings.')
        }
      } finally {
        if (!controller.signal.aborted) setBusy(false)
      }
    }
    void load()
    return () => controller.abort()
  }, [])

  async function update(method: 'PUT' | 'DELETE') {
    if (busy) return
    setBusy(true)
    setMessage('')
    setError('')
    try {
      const state = await requestSubdlSettings(undefined, method, method === 'PUT' ? key.trim() : undefined)
      setConfigured(state.configured)
      setKey('')
      setMessage(state.configured ? 'SubDL key saved.' : 'SubDL key removed.')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not update SubDL settings.')
    } finally {
      setBusy(false)
    }
  }

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (key.trim()) void update('PUT')
  }

  return (
    <section className="screen" aria-labelledby="settings-title">
      <header className="screen-header">
        <h1 id="settings-title">Settings</h1>
      </header>
      <form className="panel" onSubmit={save}>
        <div>
          <h2>SubDL subtitles</h2>
          <p>Your key is saved on this computer and used when you search for subtitles in rooms you host.</p>
        </div>
        <div className="field">
          <label htmlFor="subdl-key">{configured ? 'New SubDL API key' : 'SubDL API key'}</label>
          <input id="subdl-key" type="password" autoComplete="off" spellCheck={false} required maxLength={256}
            value={key} disabled={busy} onChange={(event) => setKey(event.currentTarget.value)} />
        </div>
        <div className="panel-actions">
          <button type="submit" disabled={busy || !key.trim()}>{configured ? 'Replace key' : 'Save key'}</button>
          {configured && <button type="button" className="secondary" disabled={busy}
            onClick={() => void update('DELETE')}>Remove key</button>}
          <a href="https://subdl.com/panel/api" target="_blank" rel="noreferrer">Get an API key</a>
        </div>
        {busy && <p role="status">{configured === undefined ? 'Loading SubDL settings…' : 'Updating SubDL settings…'}</p>}
        {!busy && !error && <p role="status">{message || (configured ? 'SubDL key saved.' : 'No SubDL key saved.')}</p>}
        {error && <p role="alert">{error}</p>}
      </form>
    </section>
  )
}

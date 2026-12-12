import { useEffect, useRef, useState, type FormEvent } from 'react'
import { roomRequest } from './rooms'
import { requestSubdlSettings } from './subdlSettings'

type SubdlResult = {
  path: string
  name: string
  release: string
  language: string
  hearing_impaired: boolean
}

type SearchResults = { movie: string; subtitles: SubdlResult[] }

const languages = [
  ['EN', 'English'], ['AR', 'Arabic'], ['FR', 'French'], ['DE', 'German'], ['HI', 'Hindi'],
  ['IT', 'Italian'], ['JA', 'Japanese'], ['KO', 'Korean'], ['FA', 'Persian'], ['PT', 'Portuguese'],
  ['ES', 'Spanish'], ['TR', 'Turkish'], ['', 'All languages'],
]

export function SubdlSearch({ roomId, title, connected, onImported }: {
  roomId: string
  title: string
  connected: boolean
  onImported: () => void
}) {
  const [configured, setConfigured] = useState<boolean>()
  const [settingsError, setSettingsError] = useState('')
  const [query, setQuery] = useState(title)
  const [language, setLanguage] = useState('EN')
  const [results, setResults] = useState<SearchResults>()
  const [selected, setSelected] = useState('')
  const [busy, setBusy] = useState<'search' | 'import'>()
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const request = useRef<AbortController | null>(null)
  const path = `current/${encodeURIComponent(roomId)}/subtitles/subdl`
  const subtitle = results?.subtitles.find((result) => result.path === selected)

  useEffect(() => {
    const controller = new AbortController()
    void requestSubdlSettings(controller.signal).then(
      (state) => {
        if (!controller.signal.aborted) setConfigured(state.configured)
      },
      () => {
        if (!controller.signal.aborted) setSettingsError('Could not check the saved SubDL key.')
      },
    )
    return () => {
      controller.abort()
      request.current?.abort()
    }
  }, [])

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!connected || !configured || request.current || !query.trim()) return
    const controller = new AbortController()
    request.current = controller
    setBusy('search')
    setResults(undefined)
    setSelected('')
    setError('')
    setMessage('')
    try {
      const next = await roomRequest<SearchResults>(`${path}/search`, controller.signal, 'POST', {
        query: query.trim(), language,
      })
      setResults(next)
    } catch (cause) {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : 'Could not search SubDL.')
      }
    } finally {
      request.current = null
      if (!controller.signal.aborted) setBusy(undefined)
    }
  }

  async function addSubtitle() {
    if (!connected || request.current || !subtitle) return
    const controller = new AbortController()
    request.current = controller
    setBusy('import')
    setError('')
    setMessage('')
    try {
      await roomRequest(`${path}/import`, controller.signal, 'POST', { path: subtitle.path, name: subtitle.name })
      if (controller.signal.aborted) return
      onImported()
      setSelected('')
      setMessage('Subtitle added for both viewers.')
    } catch (cause) {
      if (!controller.signal.aborted) {
        setError(cause instanceof Error ? cause.message : 'Could not add this subtitle from SubDL.')
      }
    } finally {
      request.current = null
      if (!controller.signal.aborted) setBusy(undefined)
    }
  }

  return (
    <details className="subtitle-search">
      <summary>Find subtitles on SubDL</summary>
      {configured === undefined && !settingsError && <p role="status">Checking SubDL settings…</p>}
      {settingsError && <p role="alert">{settingsError} <a href="#settings">Open Settings</a></p>}
      {configured === false && <p><a href="#settings">Save a SubDL API key in Settings</a> to search for subtitles.</p>}
      {configured && <form className="subtitle-search-form" onSubmit={(event) => void search(event)}>
        <div className="field">
          <label htmlFor="subtitle-query">Movie title, filename, or IMDb ID</label>
          <input id="subtitle-query" type="text" required maxLength={255} value={query}
            disabled={!connected || !!busy} onChange={(event) => setQuery(event.currentTarget.value)} />
        </div>
        <div className="field">
          <label htmlFor="subtitle-language">Language</label>
          <select id="subtitle-language" value={language} disabled={!connected || !!busy}
            onChange={(event) => setLanguage(event.currentTarget.value)}>
            {languages.map(([code, label]) => <option key={code} value={code}>{label}</option>)}
          </select>
        </div>
        <button type="submit" className="secondary" disabled={!connected || !!busy || !query.trim()}>
          Search
        </button>
      </form>}
      {results && (results.subtitles.length ? (
        <div className="subtitle-search-results">
          <div className="field">
            <label htmlFor="subdl-result">{results.movie ? `Subtitles for ${results.movie}` : 'SubDL results'}</label>
            <select id="subdl-result" value={selected} disabled={!connected || !!busy}
              onChange={(event) => {
                setSelected(event.currentTarget.value)
                setError('')
                setMessage('')
              }}>
              <option value="">Choose a release</option>
              {results.subtitles.map((result) => (
                <option key={result.path} value={result.path}>
                  {[result.language, result.release, result.hearing_impaired && 'SDH'].filter(Boolean).join(' · ')}
                </option>
              ))}
            </select>
          </div>
          <button type="button" className="secondary" disabled={!connected || !!busy || !subtitle}
            onClick={() => void addSubtitle()}>Add subtitle</button>
        </div>
      ) : <p role="status">No subtitles found. Try another title, IMDb ID, or language.</p>)}
      {busy && <p role="status">{busy === 'search' ? 'Searching SubDL…' : 'Adding subtitle…'}</p>}
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
    </details>
  )
}

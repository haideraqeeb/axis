export async function requestSubdlSettings(
  signal?: AbortSignal, method: 'GET' | 'PUT' | 'DELETE' = 'GET', apiKey?: string,
): Promise<{ configured: boolean }> {
  const timeout = AbortSignal.timeout(5000)
  const response = await fetch('/api/settings/subdl', {
    method,
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    cache: 'no-store',
    ...(method !== 'GET' && {
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ api_key: apiKey }),
    }),
  })
  const payload = await response.json().catch(() => null)
  if (!response.ok || typeof payload?.configured !== 'boolean') {
    throw new Error(payload?.error ?? 'Could not update SubDL settings. Check that Watch Party is running.')
  }
  return payload
}

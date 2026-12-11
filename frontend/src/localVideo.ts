import type { LocalVideo } from './rooms'

export type RoomFile = { roomId: string; file: File }

export function readDuration(file: File, signal: AbortSignal): Promise<number> {
  const video = document.createElement('video')
  const url = URL.createObjectURL(file)
  const deadline = AbortSignal.any([signal, AbortSignal.timeout(15000)])
  video.preload = 'metadata'

  return new Promise<number>((resolve, reject) => {
    video.onloadedmetadata = () => {
      if (Number.isFinite(video.duration) && video.duration > 0) resolve(video.duration)
      else reject(new Error('Choose an MP4 with a known duration.'))
    }
    video.onerror = () => reject(new Error('This browser could not open the MP4.'))
    const cancel = () => reject(new Error('The browser could not read the MP4 details.'))
    deadline.addEventListener('abort', cancel, { once: true })
    if (deadline.aborted) cancel()
    else video.src = url
  }).finally(() => {
    video.onloadedmetadata = null
    video.onerror = null
    video.removeAttribute('src')
    video.load()
    URL.revokeObjectURL(url)
  })
}

function readDigest(file: File, signal: AbortSignal, onProgress: (percent: number) => void): Promise<string> {
  const worker = new Worker(new URL('./fileDigest.worker.ts', import.meta.url), { type: 'module' })
  return new Promise<string>((resolve, reject) => {
    signal.addEventListener('abort', () => reject(signal.reason), { once: true })
    worker.onmessage = ({ data }) => {
      if (typeof data.sha256 === 'string') resolve(data.sha256)
      else if (data.error) reject(new Error(data.error))
      else onProgress(data.progress)
    }
    worker.onerror = () => reject(new Error('The app could not verify the selected file.'))
    if (signal.aborted) reject(signal.reason)
    else worker.postMessage(file)
  }).finally(() => worker.terminate())
}

export async function prepareLocalVideo(
  file: File,
  signal: AbortSignal,
  onProgress: (percent: number) => void,
): Promise<LocalVideo> {
  if (!file.name.toLowerCase().endsWith('.mp4') || file.size === 0) {
    throw new Error('Choose a playable MP4 file.')
  }
  const work = new AbortController()
  const combined = AbortSignal.any([signal, work.signal])
  try {
    const [duration, sha256] = await Promise.all([
      readDuration(file, combined),
      readDigest(file, combined, onProgress),
    ])
    return { duration, sha256 }
  } finally {
    work.abort()
  }
}

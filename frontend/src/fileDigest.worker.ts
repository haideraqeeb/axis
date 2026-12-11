/// <reference lib="webworker" />

import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'

const worker = self as unknown as DedicatedWorkerGlobalScope

worker.onmessage = async ({ data: file }: MessageEvent<File>) => {
  try {
    const digest = sha256.create()
    let lastProgress = -1
    for (let offset = 0; offset < file.size;) {
      const chunk = await file.slice(offset, offset + 4 * 1024 * 1024).arrayBuffer()
      if (chunk.byteLength === 0) throw new Error('Unexpected end of file')
      digest.update(new Uint8Array(chunk))
      offset += chunk.byteLength
      const progress = Math.floor(100 * offset / file.size)
      if (progress > lastProgress) {
        worker.postMessage({ progress })
        lastProgress = progress
      }
    }
    worker.postMessage({ sha256: bytesToHex(digest.digest()) })
  } catch {
    worker.postMessage({ error: 'The app could not read this MP4. Choose the file again.' })
  }
}

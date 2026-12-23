import { ApiError, DEFAULT_ERROR_MESSAGE, apiErrorFromResponse, parseJsonText } from './api'
import { keysToCamel } from './caseConvert'

export interface UploadOptions {
  headers?: Record<string, string>
  // Upload progress as a fraction from 0 to 1. Not called when the total size is unknown.
  onProgress?: (fraction: number) => void
  signal?: AbortSignal
}

function abortError(): DOMException {
  return new DOMException('The upload was aborted.', 'AbortError')
}

// XMLHttpRequest rather than fetch, because fetch has no upload progress. Same-origin XHR sends cookies by default,
// which matches api.ts's `credentials: 'same-origin'`. The FormData keys must already be snake_case.
export function uploadMultipart<T>(url: string, formData: FormData, options: UploadOptions = {}): Promise<T> {
  const { headers = {}, onProgress, signal } = options

  return new Promise<T>((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', url)
    xhr.setRequestHeader('Accept', 'application/json')
    for (const [name, value] of Object.entries(headers)) xhr.setRequestHeader(name, value)

    const onAbortSignal = () => xhr.abort()
    const cleanUp = () => signal?.removeEventListener('abort', onAbortSignal)

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress?.(Math.min(1, event.loaded / event.total))
    }

    xhr.onload = () => {
      cleanUp()
      const body = keysToCamel<unknown>(parseJsonText(xhr.responseText))
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(body as T)
      } else {
        reject(apiErrorFromResponse(xhr.status, body, xhr.getResponseHeader('Retry-After')))
      }
    }
    xhr.onerror = () => {
      cleanUp()
      reject(new ApiError(DEFAULT_ERROR_MESSAGE, 0))
    }
    xhr.ontimeout = xhr.onerror
    xhr.onabort = () => {
      cleanUp()
      reject(abortError())
    }

    if (signal?.aborted) {
      reject(abortError())
      return
    }
    signal?.addEventListener('abort', onAbortSignal)
    xhr.send(formData)
  })
}

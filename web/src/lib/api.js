const defaultBaseUrl = '/api'

function baseUrl() {
  return String(import.meta.env.VITE_API_BASE_URL || defaultBaseUrl).replace(/\/+$/, '')
}

async function requestJson(path, options = {}) {
  const response = await fetch(`${baseUrl()}${path}`, options)
  const text = await response.text()
  let data = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = text
  }
  if (!response.ok) {
    const detail = typeof data === 'string' ? data : JSON.stringify(data)
    throw new Error(`${response.status} ${response.statusText}: ${detail}`)
  }
  return data
}

export function getLiveHealth() {
  return requestJson('/health/live')
}

export function getReadyHealth() {
  return requestJson('/health/ready')
}

export function sendChat({ message, userId, sessionId, requestId, runId }) {
  return requestJson('/v1/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      user_id: userId || 'anonymous',
      session_id: sessionId || undefined,
      request_id: requestId || undefined,
      run_id: runId || undefined
    })
  })
}

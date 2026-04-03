const STORAGE_KEY = 'advait_opened_log_fps_v1'

function loadSet(): Set<string> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return new Set()
    const arr = JSON.parse(raw) as unknown
    if (!Array.isArray(arr)) return new Set()
    return new Set(arr.filter((x) => typeof x === 'string'))
  } catch {
    return new Set()
  }
}

function saveSet(s: Set<string>) {
  localStorage.setItem(STORAGE_KEY, JSON.stringify([...s]))
}

/** Stable fingerprint for a log line (matches backend log shape). */
export function logFingerprint(log: { time: string; msg: string }): string {
  let h = 0
  const s = `${log.time}\n${log.msg}`
  for (let i = 0; i < s.length; i++) h = (Math.imul(31, h) + s.charCodeAt(i)) | 0
  return `${log.time}:${h}`
}

export function markLogOpened(fingerprint: string) {
  const s = loadSet()
  s.add(fingerprint)
  saveSet(s)
}

export function isLogOpened(fingerprint: string): boolean {
  return loadSet().has(fingerprint)
}

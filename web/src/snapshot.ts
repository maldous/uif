// Only the public verification key may be compiled into the static guest site.
interface ImportMetaWithKey extends ImportMeta {
  readonly env: {readonly VITE_GUEST_PUBLIC_KEY?: string}
}
const pinned = (import.meta as ImportMetaWithKey).env.VITE_GUEST_PUBLIC_KEY
const decode = (value: string) => Uint8Array.from(atob(value), c => c.charCodeAt(0))
const count = (x: unknown) => typeof x === 'number' && Number.isInteger(x) && x >= 0 && x <= 10000000
type Summary = {at: string, expires: number, projects: number, completed: number, active: number, days: number[]}

export async function guest(): Promise<Summary | null> {
  if (!pinned) return null
  try {
    const response = await fetch('./snapshot.json', {
      cache: 'no-store', credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(1800),
    })
    if (!response.ok || !response.body) return null
    const reader = response.body.getReader()
    const bytes = new Uint8Array(2048)
    let offset = 0
    for (;;) {
      const {done, value} = await reader.read()
      if (done) break
      if (offset + value.length > bytes.length) { await reader.cancel(); return null }
      bytes.set(value, offset)
      offset += value.length
    }
    const packet = JSON.parse(new TextDecoder().decode(bytes.subarray(0, offset)))
    if (Object.keys(packet).sort().join() !== 'payload,signature') return null
    const payload = decode(packet.payload)
    const key = await crypto.subtle.importKey('raw', decode(pinned), 'Ed25519', false, ['verify'])
    if (!(await crypto.subtle.verify('Ed25519', key, decode(packet.signature), payload))) return null
    const data = JSON.parse(new TextDecoder().decode(payload))
    if (Object.keys(data).sort().join() !== 'active,at,completed,days,expires,projects,version') return null
    const {at, projects, completed, active, days, version, expires} = data
    const issued = Date.parse(at) / 1000
    const now = Date.now() / 1000
    if (version !== 1 || !Number.isSafeInteger(expires) ||
        !(issued <= now && now < expires && expires <= issued + 300) ||
        !Array.isArray(days) || days.length !== 7 || ![projects, completed, active, ...days].every(count)) return null
    return {at, expires, projects, completed, active, days}
  } catch { return null }
}

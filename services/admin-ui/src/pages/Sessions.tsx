import { useEffect, useState, type FormEvent } from 'react'
import { api } from '../api'
import type { TgSession } from '../types'

export function Sessions() {
  const [sessions, setSessions] = useState<TgSession[]>([])
  const [error, setError] = useState('')
  const [form, setForm] = useState({ label: '', api_id: '', api_hash: '', phone: '' })
  const [pending, setPending] = useState<{ login_id: string; phone_masked: string } | null>(null)
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')
  const [needPassword, setNeedPassword] = useState(false)
  const [busy, setBusy] = useState(false)

  function load() {
    api.get<TgSession[]>('/sessions').then(setSessions)
      .catch((err) => setError(err instanceof Error ? err.message : 'failed'))
  }
  useEffect(load, [])

  async function start(e: FormEvent) {
    e.preventDefault()
    setBusy(true); setError('')
    try {
      const r = await api.post<{ login_id: string; phone_masked: string }>('/sessions/login/start', {
        label: form.label, api_id: Number(form.api_id), api_hash: form.api_hash, phone: form.phone,
      })
      setPending(r); setNeedPassword(false); setCode(''); setPassword('')
    } catch (err) { setError(err instanceof Error ? err.message : 'failed') }
    finally { setBusy(false) }
  }

  async function complete(e: FormEvent) {
    e.preventDefault()
    if (!pending) return
    setBusy(true); setError('')
    try {
      await api.post<TgSession>('/sessions/login/complete', {
        login_id: pending.login_id, code, password: needPassword ? password : null,
      })
      setPending(null); setForm({ label: '', api_id: '', api_hash: '', phone: '' })
      load()
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'failed'
      if (msg.includes('password_required')) { setNeedPassword(true); setError('') }
      else setError(msg)
    } finally { setBusy(false) }
  }

  async function patch(id: string, body: Record<string, unknown>) {
    try { await api.patch(`/sessions/${id}`, body); load() }
    catch (err) { setError(err instanceof Error ? err.message : 'failed') }
  }

  return (
    <div>
      <h2>Sessions</h2>
      <p className="muted">Telegram user sessions used for searching. Session secrets are never shown.</p>
      {error && <div className="error">{error}</div>}
      <table>
        <thead><tr><th>Label</th><th>Status</th><th>Phone</th><th>TG id</th><th>Last used</th><th>Last error</th><th></th></tr></thead>
        <tbody>
          {sessions.map((s) => (
            <tr key={s.id}>
              <td><code>{s.label}</code></td>
              <td><span className={`badge ${s.enabled ? 'active' : 'suspected'}`}>{s.status}</span></td>
              <td>{s.phone_masked ?? '—'}</td>
              <td>{s.tg_user_id ?? '—'}</td>
              <td>{s.last_used_at?.slice(0, 19).replace('T', ' ') ?? '—'}</td>
              <td className="small">{s.last_error ?? '—'}</td>
              <td>
                <button className="small" onClick={() => {
                  const label = window.prompt('New label', s.label)
                  if (label && label !== s.label) void patch(s.id, { label })
                }}>rename</button>{' '}
                <button className="small" onClick={() => void patch(s.id, { enabled: !s.enabled })}>
                  {s.enabled ? 'disable' : 'enable'}
                </button>
              </td>
            </tr>
          ))}
          {!sessions.length && <tr><td colSpan={7} className="muted">no sessions yet</td></tr>}
        </tbody>
      </table>

      {!pending ? (
        <form onSubmit={start} className="login-fields">
          <h3>Add session</h3>
          <input required placeholder="label (e.g. crawler-1)" value={form.label}
            onChange={(e) => setForm({ ...form, label: e.target.value })} />
          <input required placeholder="api_id" inputMode="numeric" value={form.api_id}
            onChange={(e) => setForm({ ...form, api_id: e.target.value })} />
          <input required placeholder="api_hash" value={form.api_hash}
            onChange={(e) => setForm({ ...form, api_hash: e.target.value })} />
          <input required placeholder="phone (+123...)" value={form.phone}
            onChange={(e) => setForm({ ...form, phone: e.target.value })} />
          <button disabled={busy}>Send login code</button>
        </form>
      ) : (
        <form onSubmit={complete} className="login-fields">
          <h3>Enter code sent to {pending.phone_masked}</h3>
          <input required placeholder="login code" value={code} onChange={(e) => setCode(e.target.value)} />
          {needPassword && (
            <input required type="password" placeholder="two-step verification password"
              value={password} onChange={(e) => setPassword(e.target.value)} />
          )}
          <button disabled={busy}>Sign in</button>
        </form>
      )}
    </div>
  )
}

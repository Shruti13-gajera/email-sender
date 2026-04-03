import { useCallback, useEffect, useRef, useState } from 'react'
import {
  api,
  testConnectionSafe,
  ApiHttpError,
  type AccountRow,
  type LogEntry,
  type ReceiverRow,
  type StatsResponse,
} from '../lib/api'
import '../App.css'
import { AccountsCard } from '../ui/AccountsCard'
import { ActivityCard } from '../ui/ActivityCard'
import { Header } from '../ui/Header'
import { ReceiversCard } from '../ui/ReceiversCard'
import { StatsRow } from '../ui/StatsRow'
import { ToastViewport } from '../ui/Toast'
import '../ui/dashboard.css'

const POLL_MS = 5000

function errMsg(err: unknown): string {
  if (err instanceof ApiHttpError) {
    const b = err.body as { message?: string } | null
    return b?.message ?? err.message
  }
  if (err instanceof Error) return err.message
  return 'Request failed'
}

function rampDayFromStats(s: StatsResponse): number {
  const startStr = s.warmup_start_date
  if (!startStr || typeof startStr !== 'string') return 1
  const start = new Date(startStr)
  if (Number.isNaN(start.getTime())) return 1
  const day = Math.floor((Date.now() - start.getTime()) / (1000 * 60 * 60 * 24)) + 1
  return Math.max(1, day)
}

export function DashboardPage() {
  const [conn, setConn] = useState<'live' | 'idle' | 'disconnected'>('disconnected')
  const [autoRecovery, setAutoRecovery] = useState(false)
  const [stats, setStats] = useState<StatsResponse>({})
  const [accounts, setAccounts] = useState<AccountRow[]>([])
  const [receivers, setReceivers] = useState<ReceiverRow[]>([])
  const [logs, setLogs] = useState<LogEntry[]>([])
  const [starting, setStarting] = useState(false)
  const [stopping, setStopping] = useState(false)
  const [edit, setEdit] = useState<AccountRow | null>(null)
  const [editName, setEditName] = useState('')
  const [editCompany, setEditCompany] = useState('')
  const wasOffline = useRef(false)

  const [toasts, setToasts] = useState<Array<{ id: string; type: 'success' | 'warning' | 'error' | 'info'; msg: string }>>([])

  const toast = useCallback((msg: string, type: 'success' | 'warning' | 'error' | 'info' = 'success') => {
    const id = `${Date.now()}_${Math.random().toString(16).slice(2)}`
    setToasts((t) => [...t, { id, msg, type }])
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4000)
  }, [])

  const refreshAll = useCallback(async () => {
    try {
      const [st, acc, recv, lg, stt] = await Promise.all([
        api.getStatus(),
        api.getAccounts(),
        api.getReceivers(),
        api.getLogs(),
        api.getStats(),
      ])
      setConn(st.status === 'running' ? 'live' : 'idle')
      setAutoRecovery(Boolean(st.auto_recovery))
      setAccounts(acc)
      setReceivers(recv)
      setLogs(lg)
      setStats(stt)
      if (wasOffline.current) {
        wasOffline.current = false
        toast('Connection restored', 'success')
      }
    } catch {
      setConn('disconnected')
      if (!wasOffline.current) {
        wasOffline.current = true
        toast('Lost connection to server', 'error')
      }
    }
  }, [toast])

  useEffect(() => {
    void refreshAll()
    const id = window.setInterval(() => void refreshAll(), POLL_MS)
    return () => window.clearInterval(id)
  }, [refreshAll])

  const onStart = async () => {
    setStarting(true)
    try {
      await api.postStart()
      toast('Warm-up engine ignited', 'success')
      await refreshAll()
    } catch (e) {
      toast(errMsg(e), 'error')
    } finally {
      setStarting(false)
    }
  }

  const onStop = async () => {
    setStopping(true)
    try {
      await api.postStop()
      toast('Warm-up engine stopped', 'warning')
      await refreshAll()
    } catch (e) {
      toast(errMsg(e), 'error')
    } finally {
      setStopping(false)
    }
  }

  const onToggleAuto = async (v: boolean) => {
    const prev = autoRecovery
    setAutoRecovery(v)
    try {
      await api.postSettings({ auto_recovery: v })
      toast(`Auto-recovery ${v ? 'enabled' : 'disabled'}`, 'success')
    } catch (e) {
      setAutoRecovery(prev)
      toast(errMsg(e), 'error')
    }
  }

  const onAddReceiver = async (name: string, email: string) => {
    try {
      await api.postReceivers({ name, email })
      toast('Receiver added', 'success')
      await refreshAll()
    } catch (e) {
      toast(errMsg(e), 'error')
    }
  }

  const onDeleteReceiver = async (email: string) => {
    if (!window.confirm(`Remove ${email}?`)) return
    try {
      await api.deleteReceiver(email)
      toast('Receiver deleted', 'success')
      await refreshAll()
    } catch (e) {
      toast(errMsg(e), 'error')
    }
  }

  const onTest = async (email: string) => {
    toast(`Testing ${email}…`, 'info')
    const r = await testConnectionSafe(email)
    toast(r.success ? `SMTP OK: ${email}` : `SMTP failed: ${r.message}`, r.success ? 'success' : 'error')
  }

  const openEdit = (acc: AccountRow) => {
    setEdit(acc)
    setEditName(acc.name ?? '')
    setEditCompany(acc.company ?? '')
  }

  const saveEdit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!edit) return
    try {
      const res = await api.postAccountsUpdate({
        email: edit.email,
        name: editName.trim(),
        company: editCompany.trim(),
      })
      if (res.success) {
        toast('Account updated', 'success')
        setEdit(null)
        await refreshAll()
      } else {
        toast(res.message || 'Update failed', 'error')
      }
    } catch (err) {
      toast(errMsg(err), 'error')
    }
  }

  const totalSent = Number(stats.total_messages ?? 0)
  const successRate = typeof stats.success_rate === 'string' ? stats.success_rate : '--%'
  const rampDay = rampDayFromStats(stats)

  return (
    <div className="app-shell">
      <div className="container">
        <Header
          conn={conn}
          autoRecovery={autoRecovery}
          onToggleAutoRecovery={(v) => void onToggleAuto(v)}
          onStart={() => void onStart()}
          onStop={() => void onStop()}
          starting={starting}
          stopping={stopping}
        />
        <StatsRow totalSent={totalSent} successRate={successRate} contacts={receivers.length} rampDay={rampDay} />
        <div className="grid">
          <div>
            <ReceiversCard receivers={receivers} onAdd={onAddReceiver} onDelete={onDeleteReceiver} />
            <AccountsCard accounts={accounts} onTest={(em) => void onTest(em)} onEdit={openEdit} />
          </div>
          <div>
            <ActivityCard logs={logs} />
            <div className="hint" style={{ marginTop: 12 }}>
              <strong>Open pixel URL</strong>:{' '}
              <span className="mono">
                {typeof window !== 'undefined' ? window.location.origin : ''}/t/&lt;encodeURIComponent(fingerprint)&gt;
              </span>
            </div>
          </div>
        </div>
      </div>

      {edit && (
        <div className="modal-backdrop" role="presentation" onClick={() => setEdit(null)}>
          <div className="modal glass" role="dialog" onClick={(ev) => ev.stopPropagation()}>
            <h2>EDIT ACCOUNT</h2>
            <form onSubmit={(e) => void saveEdit(e)}>
              <input type="hidden" value={edit.email} readOnly />
              <label>Email</label>
              <input value={edit.email} readOnly />
              <label>Display name</label>
              <input value={editName} onChange={(e) => setEditName(e.target.value)} required />
              <label>Company</label>
              <input value={editCompany} onChange={(e) => setEditCompany(e.target.value)} />
              <div className="modal-actions">
                <button type="button" className="btn btn-ghost" onClick={() => setEdit(null)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary">
                  Save
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <ToastViewport toasts={toasts} />
    </div>
  )
}

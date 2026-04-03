import { useEffect } from 'react'
import { useParams } from 'react-router-dom'
import { markLogOpened } from '../lib/openTracking'
import '../App.css'

export function TrackerPage() {
  const { messageId } = useParams()

  useEffect(() => {
    if (!messageId) return
    try {
      const fp = decodeURIComponent(messageId)
      markLogOpened(fp)
    } catch {
      markLogOpened(messageId)
    }
  }, [messageId])

  return (
    <div className="app-shell">
      <div className="container">
        <div className="glass" style={{ padding: 18, maxWidth: 640, margin: '100px auto 0' }}>
          <p style={{ margin: 0, color: 'var(--muted)' }}>Tracking</p>
          <h1 style={{ margin: '8px 0', fontSize: 20 }}>Open recorded</h1>
          <p style={{ color: 'var(--muted2)', fontSize: 13, wordBreak: 'break-all' }}>{messageId}</p>
          <p style={{ color: 'var(--muted)', fontSize: 13, marginTop: 16 }}>You can close this tab.</p>
        </div>
      </div>
    </div>
  )
}

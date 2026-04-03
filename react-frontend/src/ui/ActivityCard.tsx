import type { LogEntry } from '../lib/api'
import { isLogOpened, logFingerprint } from '../lib/openTracking'
import './dashboard.css'

function timePart(time: string) {
  if (time.includes(' ')) return time.split(' ')[1] ?? time
  return time
}

function tagsForMsg(msg: string, opened: boolean) {
  const tags: { label: string; cls: string }[] = []
  if (opened) tags.push({ label: 'OPENED', cls: 'tag opened' })
  if (msg.includes('[INBOX]')) tags.push({ label: 'RECEIVED', cls: 'tag inbox' })
  else if (msg.includes('[SPAM]')) tags.push({ label: 'RECEIVED', cls: 'tag spam' })
  return tags
}

export function ActivityCard({ logs }: { logs: LogEntry[] }) {
  return (
    <section className="section">
      <div className="section-header">
        <div className="section-title">LIVE ACTIVITY</div>
        <div className="stream">
          <span className="pulse" /> STREAMING
        </div>
      </div>
      <div className="activity glass">
        <div className="activity-inner">
          {logs.map((log) => {
            const fp = logFingerprint(log)
            const opened = isLogOpened(fp)
            const tags = tagsForMsg(log.msg, opened)
            return (
              <div className="log" key={fp}>
                <div className="log-time">[{timePart(log.time)}]</div>
                <div className="log-msg">
                  <span className="log-text">{log.msg}</span>
                  {tags.map((t) => (
                    <span key={t.label + t.cls} className={t.cls}>
                      {t.label}
                    </span>
                  ))}
                </div>
              </div>
            )
          })}
        </div>
      </div>
      <div className="hint">
        Open tracking (front-end only): fingerprint = hash of backend <span className="mono">time</span> + <span className="mono">msg</span>.
        Visit <span className="mono">/t/&lt;encodeURIComponent(fingerprint)&gt;</span> or embed it as a tracking pixel (recipient must be able to reach this site).
      </div>
    </section>
  )
}

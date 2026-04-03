import type { AccountRow } from '../lib/api'
import './dashboard.css'

function pct(sent: number, limit: number) {
  if (!limit) return 0
  return Math.max(0, Math.min(100, Math.round((sent / limit) * 100)))
}

export function AccountsCard(props: {
  accounts: AccountRow[]
  onTest: (email: string) => void
  onEdit: (acc: AccountRow) => void
}) {
  return (
    <section className="section">
      <div className="section-header">
        <div className="section-title">ACTIVE ACCOUNTS</div>
        <div className="count-pill">{props.accounts.length}</div>
      </div>
      <div className="accounts">
        {props.accounts.map((a) => (
          <div className="account glass" key={a.email}>
            <div className="account-top">
              <div>
                <div className="account-email">{a.email}</div>
                <div className="account-sub">
                  {a.name ?? '—'} | {a.company || 'Private'}
                </div>
              </div>
              <div className="account-right">
                <button type="button" className="icon-btn" title="Edit" onClick={() => props.onEdit(a)}>
                  ✎
                </button>
                <button type="button" className="icon-btn" title="Test connection" onClick={() => props.onTest(a.email)}>
                  ⟲
                </button>
                <div className="day-tag">DAY {a.day}</div>
              </div>
            </div>
            <div className="progress">
              <div className="progress-labels">
                <span>Sent: {a.sent_today}</span>
                <span>Limit: {a.limit_today}</span>
              </div>
              <div className="bar">
                <div className="fill" style={{ width: `${pct(a.sent_today, a.limit_today)}%` }} />
              </div>
            </div>
          </div>
        ))}
      </div>
    </section>
  )
}

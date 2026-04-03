import './dashboard.css'

export function StatsRow(props: {
  totalSent: number
  successRate: string
  contacts: number
  rampDay: number
}) {
  return (
    <section className="stats">
      <div className="stat glass">
        <div className="stat-title">TOTAL SENT</div>
        <div className="stat-value">{props.totalSent}</div>
        <div className="stat-meta">Across all accounts</div>
      </div>
      <div className="stat glass">
        <div className="stat-title">SUCCESS RATE</div>
        <div className="stat-value">{props.successRate}</div>
        <div className="stat-meta">24-hour average</div>
      </div>
      <div className="stat glass">
        <div className="stat-title">CONTACTS</div>
        <div className="stat-value">{props.contacts}</div>
        <div className="stat-meta">In address book</div>
      </div>
      <div className="stat glass">
        <div className="stat-title">RAMP STATUS</div>
        <div className="stat-value">Day {props.rampDay}</div>
        <div className="stat-meta">Ramp-up progress</div>
      </div>
    </section>
  )
}

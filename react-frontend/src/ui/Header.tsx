import './dashboard.css'

type Conn = 'live' | 'idle' | 'disconnected'

export function Header(props: {
  conn: Conn
  autoRecovery: boolean
  onToggleAutoRecovery: (v: boolean) => void
  onStart: () => void
  onStop: () => void
  starting: boolean
  stopping: boolean
}) {
  const label =
    props.conn === 'disconnected' ? 'DISCONNECTED' : props.conn === 'live' ? 'LIVE' : 'IDLE'

  return (
    <header className="header">
      <div className="brand">
        <div className="orb" aria-hidden />
        <div>
          <div className="brand-name">ADVAIT</div>
          <div className="brand-sub">v2.5 · API</div>
        </div>
      </div>
      <div className="topbar">
        <div className="toggle">
          <label className="switch">
            <input
              type="checkbox"
              checked={props.autoRecovery}
              onChange={(e) => props.onToggleAutoRecovery(e.target.checked)}
              disabled={props.conn === 'disconnected'}
            />
            <span className="slider" />
          </label>
          <span className="toggle-label">AUTO-RECOVERY</span>
        </div>
        <div className={`status ${props.conn === 'live' ? 'running' : ''} ${props.conn === 'disconnected' ? 'disconnected' : ''}`}>
          <span className="dot" />
          <span className="status-text">{label}</span>
        </div>
        <div className="actions">
          {props.conn !== 'live' ? (
            <button className="btn btn-primary" onClick={props.onStart} disabled={props.starting || props.conn === 'disconnected'}>
              {props.starting ? 'STARTING…' : 'START WARMUP'}
            </button>
          ) : (
            <button className="btn btn-danger" onClick={props.onStop} disabled={props.stopping}>
              {props.stopping ? 'STOPPING…' : 'STOP'}
            </button>
          )}
        </div>
      </div>
    </header>
  )
}

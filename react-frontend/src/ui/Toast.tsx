import './dashboard.css'

export function ToastViewport({
  toasts,
}: {
  toasts: Array<{ id: string; type: 'success' | 'warning' | 'error' | 'info'; msg: string }>
}) {
  return (
    <div className="toast-viewport" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={`toast ${t.type}`}>
          <div className="toast-dot" />
          <div>{t.msg}</div>
        </div>
      ))}
    </div>
  )
}

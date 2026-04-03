import { useState } from 'react'
import type { ReceiverRow } from '../lib/api'
import './dashboard.css'

export function ReceiversCard(props: {
  receivers: ReceiverRow[]
  onAdd: (name: string, email: string) => Promise<void>
  onDelete: (email: string) => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')

  return (
    <section className="card glass">
      <div className="card-header">
        <div className="card-title">MANAGE RECEIVERS</div>
        <button type="button" className="btn btn-secondary" onClick={() => setOpen((v) => !v)}>
          {open ? 'CANCEL' : 'ADD NEW'}
        </button>
      </div>
      {open && (
        <form
          className="receiver-form"
          onSubmit={async (e) => {
            e.preventDefault()
            await props.onAdd(name, email)
            setName('')
            setEmail('')
            setOpen(false)
          }}
        >
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" required />
          <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email Address" type="email" required />
          <button type="submit" className="btn btn-primary">
            ADD RECEIVER
          </button>
        </form>
      )}
      <div className="table">
        <div className="thead">
          <div>NAME</div>
          <div>EMAIL</div>
          <div />
        </div>
        <div className="tbody">
          {props.receivers.map((r) => (
            <div className="tr" key={r.email}>
              <div className="td">{r.name || '—'}</div>
              <div className="td mono">{r.email}</div>
              <div className="td right">
                <button
                  type="button"
                  className="icon-btn danger"
                  title="Delete"
                  onClick={() => void props.onDelete(r.email)}
                >
                  ✕
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  )
}

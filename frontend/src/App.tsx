import { useCallback, useEffect, useState } from 'react'
import { type Invoice, type InvoiceSummary, getInvoice, listInvoices, rupees, uploadInvoice } from './api'
import InvoiceView from './InvoiceView'
import Upload from './Upload'

export const STATUS = { approved: 'Approved', needs_review: 'Needs review', rejected: 'Rejected' }

export default function App() {
  const [invoices, setInvoices] = useState<InvoiceSummary[] | null>(null)
  const [selected, setSelected] = useState<Invoice | null>(null)
  const [onlyWaiting, setOnlyWaiting] = useState(false)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')

  const refresh = useCallback(async () => setInvoices(await listInvoices()), [])

  useEffect(() => {
    refresh().catch((e) => setError(e.message))
  }, [refresh])

  async function run(label: string, action: () => Promise<Invoice>) {
    setBusy(label)
    setError('')
    try {
      setSelected(await action())
      await refresh()
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy('')
    }
  }

  const waiting = invoices?.filter((i) => i.status === 'needs_review') ?? []
  const shown = onlyWaiting ? waiting : (invoices ?? [])

  return (
    <div className="app">
      <aside>
        <header>
          <h1>Invoice Checking Agent</h1>
          <p>Checks supplier invoices against purchase orders. People decide the doubtful ones.</p>
        </header>
        <Upload busy={busy !== ''} onFile={(file) => run('Reading and checking the invoice…', () => uploadInvoice(file))} />
        <p className="private">
          Only this browser can see your invoices, and they are deleted after 7 days without use. This is a demo: please do not
          upload real invoices.
        </p>
        <div className="tabs" role="group" aria-label="Filter invoices">
          <button aria-pressed={!onlyWaiting} onClick={() => setOnlyWaiting(false)}>
            All <span>{invoices?.length ?? 0}</span>
          </button>
          <button aria-pressed={onlyWaiting} onClick={() => setOnlyWaiting(true)}>
            Needs review <span>{waiting.length}</span>
          </button>
        </div>
        <ul className="queue">
          {shown.map((i) => (
            <li key={i.id}>
              <button aria-current={selected?.id === i.id} disabled={busy !== ''} onClick={() => run('Opening…', () => getInvoice(i.id))}>
                <strong>{i.number ?? i.filename}</strong>
                <span>{i.total ? rupees(i.total) : 'Not read'}</span>
                <small className={`status ${i.status}`}>{STATUS[i.status]}</small>
                <small>{i.issues.length ? `${i.issues.length} problem${i.issues.length > 1 ? 's' : ''}` : 'No problems'}</small>
              </button>
            </li>
          ))}
          {invoices && !shown.length && (
            <li className="empty">{onlyWaiting ? 'Nothing is waiting for you.' : 'No invoices yet. Upload one or try a sample.'}</li>
          )}
        </ul>
      </aside>
      <main>
        {error && (
          <p className="error" role="alert">
            {error} <button onClick={() => setError('')}>Dismiss</button>
          </p>
        )}
        <p className="busy" role="status" hidden={!busy}>
          {busy}
        </p>
        {selected ? (
          <InvoiceView key={selected.id} invoice={selected} busy={busy !== ''} run={run} />
        ) : (
          <section className="intro">
            <h2>How it works</h2>
            <ol>
              <li><b>Gemini reads the PDF</b> and copies every value.</li>
              <li><b>The agent finds the purchase order,</b> even when products are worded differently or the order number is missing.</li>
              <li><b>Plain code checks the money:</b> prices, quantities, GST, totals, bank account and duplicates.</li>
              <li><b>Only a perfect invoice is approved automatically.</b> Anything else waits for a person.</li>
            </ol>
          </section>
        )}
      </main>
    </div>
  )
}

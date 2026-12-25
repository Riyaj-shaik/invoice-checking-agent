import { useEffect, useState } from 'react'
import { type Invoice, type Order, decide, fileUrl, listOrders, rupees } from './api'

const TITLES: Record<string, string> = {
  price_too_high: 'Price above the order',
  quantity_too_high: 'More than we received',
  wrong_math: 'Totals do not add up',
  wrong_gst: 'Wrong GST',
  duplicate: 'Duplicate invoice',
  possible_duplicate: 'Possible duplicate',
  bank_changed: 'Bank account changed',
  gstin_mismatch: 'GSTIN does not match',
  not_ordered: 'Item not ordered',
  no_order: 'No matching order',
  order_closed: 'Order is closed',
  wrong_po_number: 'Wrong order number',
  unknown_vendor: 'Unknown vendor',
  over_limit: 'Large amount',
  could_not_read: 'Could not read the file',
}
const CANNOT_APPROVE = ['duplicate', 'unknown_vendor', 'could_not_read']

type Props = { invoice: Invoice; busy: boolean; run: (label: string, action: () => Promise<Invoice>) => void }

export default function InvoiceView({ invoice, busy, run }: Props) {
  const [orders, setOrders] = useState<Order[]>([])
  const [note, setNote] = useState('')

  useEffect(() => {
    listOrders().then(setOrders, () => setOrders([]))
  }, [invoice.status])

  const waiting = invoice.status === 'needs_review'
  const canApprove = !invoice.issues.some((i) => CANNOT_APPROVE.includes(i.code))
  const order = orders.find((o) => o.number === invoice.match?.po_number)
  const verdict = waiting
    ? 'Needs your decision'
    : `${invoice.status === 'approved' ? 'Approved' : 'Rejected'} ${invoice.decided_by === 'agent' ? 'automatically' : 'by a person'}`

  return (
    <div className="invoice">
      <section className="result">
        <div className={`verdict ${invoice.status}`}>
          <h2>{verdict}</h2>
          <p>
            {invoice.data?.vendor_name ?? invoice.filename}
            {invoice.number && ` · ${invoice.number}`}
            {invoice.total && ` · ${rupees(invoice.total)}`}
          </p>
          {invoice.note && <p>Note: {invoice.note}</p>}
        </div>

        {invoice.issues.length > 0 && (
          <ul className="issues" aria-label="Problems found">
            {invoice.issues.map((issue, i) => (
              <li key={i}>
                <b>{TITLES[issue.code] ?? issue.code}</b>
                {issue.message}
              </li>
            ))}
          </ul>
        )}

        {waiting && (
          <form className="decision" onSubmit={(e) => e.preventDefault()}>
            <label>
              Note <small>(why you decided this)</small>
              <input value={note} maxLength={300} onChange={(e) => setNote(e.target.value)} placeholder="Called the vendor to confirm" />
            </label>
            <div>
              {canApprove && (
                <button className="approve" disabled={busy || !note.trim()} onClick={() => run('Saving…', () => decide(invoice.id, true, note.trim()))}>
                  Approve anyway
                </button>
              )}
              <button className="reject" disabled={busy} onClick={() => run('Saving…', () => decide(invoice.id, false, note.trim()))}>
                Reject
              </button>
            </div>
            <small>{canApprove ? 'A note is needed to approve.' : 'This invoice can only be rejected.'}</small>
          </form>
        )}

        {invoice.data && (
          <>
            <h3>Invoice compared with {order ? order.number : 'our orders'}</h3>
            <div className="table">
              <table>
                <thead>
                  <tr><th>Item</th><th>Billed</th><th>Received</th><th>Price</th><th>Agreed</th><th>GST</th></tr>
                </thead>
                <tbody>
                  {invoice.data.lines.map((line, i) => {
                    const id = invoice.match?.lines.find((m) => m.invoice_line === i)?.order_line_id
                    const ordered = order?.lines.find((l) => l.id === id)
                    const flag = (bad: boolean) => (bad ? 'bad' : undefined)
                    return (
                      <tr key={i}>
                        <td>
                          {line.description}
                          {ordered && ordered.description !== line.description && <small>Our order: {ordered.description}</small>}
                        </td>
                        <td className={flag(!!ordered && line.quantity > Number(ordered.received))}>{line.quantity}</td>
                        <td>{ordered ? Number(ordered.received) : '–'}</td>
                        <td className={flag(!!ordered && line.unit_price > Number(ordered.unit_price))}>{rupees(line.unit_price)}</td>
                        <td>{ordered ? rupees(ordered.unit_price) : 'Not ordered'}</td>
                        <td className={flag(!!ordered && line.gst_rate !== Number(ordered.gst_rate))}>{line.gst_rate}%</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </>
        )}

        {invoice.steps.length > 0 && (
          <>
            <h3>What happened</h3>
            <ol className="steps">
              {invoice.steps.map((step, i) => (
                <li key={i}>{step}</li>
              ))}
            </ol>
          </>
        )}
      </section>
      <iframe title="Original invoice" src={fileUrl(invoice.id) + '#toolbar=0&navpanes=0'} />
    </div>
  )
}

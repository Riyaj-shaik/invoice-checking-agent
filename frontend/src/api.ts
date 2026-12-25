export type Status = 'approved' | 'needs_review' | 'rejected'
export type Issue = { code: string; message: string }

export type InvoiceSummary = {
  id: number
  filename: string
  status: Status
  decided_by: 'agent' | 'person' | null
  number: string | null
  date: string | null
  total: string | null
  issues: Issue[]
}

export type InvoiceLine = { description: string; quantity: number; unit_price: number; gst_rate: number; amount: number }

export type Invoice = InvoiceSummary & {
  data: { vendor_name: string; po_number: string | null; lines: InvoiceLine[] } | null
  match: { po_number: string | null; lines: { invoice_line: number; order_line_id: number }[] } | null
  steps: string[]
  note: string | null
}

export type OrderLine = { id: number; description: string; unit_price: string; gst_rate: string; received: string; billed: string }
export type Order = { number: string; vendor: string; open: boolean; lines: OrderLine[] }

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch('/api' + path, init).catch(() => {
    throw new Error('Cannot reach the server. Check your connection.')
  })
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(typeof body?.detail === 'string' ? body.detail : 'Something went wrong. Please try again.')
  }
  return body
}

export const listInvoices = () => request<InvoiceSummary[]>('/invoices')
export const getInvoice = (id: number) => request<Invoice>(`/invoices/${id}`)
export const listOrders = () => request<Order[]>('/orders')
export const fileUrl = (id: number) => `/api/invoices/${id}/file`

export function uploadInvoice(file: File) {
  const body = new FormData()
  body.append('file', file)
  return request<Invoice>('/invoices', { method: 'POST', body })
}

export const decide = (id: number, approve: boolean, note: string) =>
  request<Invoice>(`/invoices/${id}/decision`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ approve, note }),
  })

const inr = new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR' })
export const rupees = (value: string | number) => inr.format(Number(value))

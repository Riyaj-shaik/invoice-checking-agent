// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import App from './App'

const waiting = {
  id: 1, filename: 'a.pdf', status: 'needs_review', decided_by: null, number: 'SK/26-101', date: '2026-11-05', total: '5074.00',
  issues: [{ code: 'price_too_high', message: 'charged 43.0, agreed 42.00.' }], note: null, steps: ['Read invoice SK/26-101'],
  data: { vendor_name: 'Sai Krishna', po_number: 'PO-1001', lines: [{ description: 'Box', quantity: 100, unit_price: 43, gst_rate: 18, amount: 4300 }] },
  match: { po_number: 'PO-1001', lines: [{ invoice_line: 0, order_line_id: 1 }] },
}
const orders = [{ number: 'PO-1001', vendor: 'Sai Krishna', open: true, lines: [{ id: 1, description: 'Corrugated Box', unit_price: '42.00', gst_rate: '18.0', received: '1000.00', billed: '0.00' }] }]
let invoice: object
let sent: [string, unknown][]
let uploadError: string | null

beforeEach(() => {
  invoice = waiting
  sent = []
  uploadError = null
  vi.stubGlobal('fetch', async (url: string, init?: RequestInit) => {
    const reply = (body: unknown, ok = true) => ({ ok, json: async () => body })
    if (init?.method === 'POST') {
      sent.push([url, init.body])
      if (uploadError) return reply({ detail: uploadError }, false)
      if (url.endsWith('/decision')) invoice = { ...waiting, status: 'approved', decided_by: 'person', note: 'ok' }
      return reply(invoice)
    }
    if (url === '/api/orders') return reply(orders)
    return reply(url === '/api/invoices' ? [invoice] : invoice)
  })
})
afterEach(cleanup)

const open = async () => {
  render(<App />)
  fireEvent.click(await screen.findByRole('button', { name: /SK\/26-101/ }))
  await screen.findByText('Needs your decision')
}

test('shows the problem beside the agreed price', async () => {
  await open()
  expect(screen.getByText('Price above the order')).toBeTruthy()
  expect((await screen.findByText('Our order: Corrugated Box'))).toBeTruthy()
  expect(screen.getByText('₹43.00').className).toBe('bad')
})

test('approving needs a note, then records the decision', async () => {
  await open()
  const approve = screen.getByRole('button', { name: 'Approve anyway' }) as HTMLButtonElement
  expect(approve.disabled).toBe(true)
  fireEvent.change(screen.getByLabelText(/Note/), { target: { value: ' Called them ' } })
  fireEvent.click(approve)
  await screen.findByText('Approved by a person')
  expect(sent).toEqual([['/api/invoices/1/decision', JSON.stringify({ approve: true, note: 'Called them' })]])
})

test('a duplicate can only be rejected', async () => {
  invoice = { ...waiting, issues: [{ code: 'duplicate', message: 'We already have it.' }] }
  await open()
  expect(screen.queryByRole('button', { name: 'Approve anyway' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Reject' })).toBeTruthy()
})

test('shows the server message when an upload fails', async () => {
  uploadError = 'The AI service is busy. Please try again in a minute.'
  render(<App />)
  fireEvent.change(await screen.findByLabelText(/Upload an invoice/), { target: { files: [new File(['x'], 'a.pdf')] } })
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('AI service is busy'))
})

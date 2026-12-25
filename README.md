# Invoice Checking Agent

Checks supplier invoices against purchase orders before anyone pays them. Correct invoices are approved automatically. Anything doubtful waits for a person, with the reason beside the original PDF.

All companies, orders and invoices in this repository are fictional.

## How it works

```
PDF -> Gemini reads it -> code looks for an exact match -> checks in plain code -> approved
                              | not found                       | any problem
                              v                                 v
                        agent with tools                  person decides
```

1. **Read.** Gemini copies every value from the PDF into a fixed structure.
2. **Match.** If the invoice names the order and uses its exact wording, plain code matches them. Otherwise a LangGraph agent uses tools to look up vendors and orders, and matches products that are worded differently ("Xerox paper A4 75gsm ream" is "A4 Copier Paper 75 GSM, 500 sheets").
3. **Check.** Plain code compares prices, quantities received, GST, totals, GSTIN, bank account and earlier invoices.
4. **Decide.** Only an invoice with no problems, up to Rs. 1,00,000, is approved automatically.

## Design decisions

- **The AI never approves anything.** It reads and matches; `app/checks.py` decides. A note on the invoice saying "already approved by the CFO" therefore changes nothing.
- **The agent's answer is checked too.** An order from another vendor, or a line from another order, is refused. If the agent gives up, a person decides.
- **The agent runs only when it is needed**, which saves time and requests.
- **A vendor cannot bill for more than we received.** Each approval adds to the billed quantity, and the next invoice can only use what is left.
- **Two copies sent together cannot both pass.** On PostgreSQL, the vendor's row is locked while an invoice is checked and saved.
- **A person cannot approve a duplicate or an unknown vendor**, and must write a note to approve anything else.
- **Every visitor gets a private workspace** with their own copy of the orders, and no sign-up. A random key in an HttpOnly cookie opens it; the database stores only the hash. Every query, including the agent's tools, is limited to that workspace.
- **Uploads are limited** to 20 per visitor and 100 in total in 24 hours. The visitor's address is counted as well, so clearing cookies does not reset the limit.
- **If Gemini is busy, nothing is saved**, so the same file can be sent again.

## Run it

You need Python 3.12, Node.js 22 or later and a free [Gemini API key](https://aistudio.google.com/apikey).

```bash
python -m venv .venv
.venv\Scripts\activate            # Mac or Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # then add your key
cd frontend && npm install && npm run build && cd ..
uvicorn app.main:app
```

Open http://127.0.0.1:8000.

## Tests and evaluation

```bash
pip install -r requirements-dev.txt
python -m pytest                  # Fake Gemini: no key needed
cd frontend && npm test
python -m evaluation.run          # Real Gemini: 50 invoices, about 8 minutes on the free plan
```

`evaluation/make_invoices.py` makes 20 correct invoices and 30 with one planted problem each. Set 1 was used while building. Set 2 (`--seed 2`) was not, so its results are the ones to trust:

| 50 unseen invoices | This app | Gemini deciding alone |
|---|---|---|
| Bad invoices stopped | 30 of 30 | 28 of 30 |
| Correct invoices approved | 20 of 20 | 15 of 20 |

Gemini alone (`--ai-only`) got the same rules and records in one prompt. It approved a wrong total and a wrong GSTIN, and rejected correct invoices, for example by mixing up the state rules for GST. This is one run with `gemini-3.5-flash-lite`; results can vary between runs and models.

## Limitations

- A workspace belongs to one browser. Clearing cookies loses it, and unused ones are deleted after 7 days. A real product would need logins and roles.
- People who share one internet address, such as an office, also share the visitor limit.
- The evaluation invoices are generated, so they are tidier than real scans.
- An invoice can use only one purchase order.
- Quantities are tracked for the whole order line, not for each delivery. A repeated invoice with a new number and a different date or total can pass if enough goods are still unbilled. Linking invoices to delivery receipts would fix this.
- SQLite has no row locks, so use PostgreSQL when several people upload at once.

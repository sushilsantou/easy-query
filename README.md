# easy-query: an AI front desk for small businesses

A chat assistant that sits on a small business's website, answers visitors' questions from
**the business's own information**, captures leads when someone wants to sign up, and gives
the owner a dashboard of every inquiry.

This repo ships with a demo for **Northline Fitness**, a fictional gym in Ottawa.

| Chat answering from the business's docs | Lead capture | Owner dashboard |
| --- | --- | --- |
| ![Chat answering a price question](docs/screenshots/chat.png) | ![Lead form in the chat](docs/screenshots/lead-form.png) | ![Owner dashboard](docs/screenshots/dashboard.png) |

| Visitor side | Owner side |
| --- | --- |
| Chat bubble on any website, one `<script>` line | Dashboard at `/admin` |
| Answers prices, classes, hours and policies from the business's docs | Every lead, with status (new / contacted / won / lost) |
| Says "I don't know" instead of making things up | Questions the assistant couldn't answer, grouped, so the owner knows what to add |
| Lead form when someone wants to join, book or be called back | Full transcript of every conversation |

## How it works

```
visitor question
   │
   ▼
BM25 search over business/knowledge/*.md      ← the business's own docs, split by "## " section
   │  top 4 sections
   ▼
Gemini (JSON reply: answer, answered, lead_intent)   ← told to answer ONLY from those sections
   │                    │
   │   no key / quota / network error?
   │                    └──► offline mode: reply with the best-matching section directly
   ▼
SQLite: conversation, messages, leads  ──►  owner dashboard
```

- **Grounded answers.** The model only sees the retrieved sections and is told not to invent
  prices or policies. When the docs don't cover something, it says so, and the question appears in
  the dashboard's "couldn't answer" list.
- **It never breaks in front of a client.** If the Gemini key is missing or the free-tier quota runs
  out, the app falls back to answering straight from the knowledge base.
- **Cheap to run.** Retrieval is local keyword search (no embedding calls), so each question costs
  one Gemini call. A per-visitor rate limit protects the quota.

## Run it

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env               # then paste your Gemini key into .env (optional)
python scripts/seed_demo.py --reset  # optional: sample conversations and leads for the dashboard
python run.py
```

- Website + assistant: <http://localhost:8000>  (add `#chat` to the URL to open the chat straight away)
- Owner dashboard: <http://localhost:8000/admin>  (demo password `demo123`, change it in `.env`)
- API docs: <http://localhost:8000/docs>

Get a free Gemini key at <https://aistudio.google.com/apikey> and put it in `.env` as
`GEMINI_API_KEY`. Without one the app runs in offline mode. The dashboard header shows which mode is on.

Run the tests with `pytest`.

## Set it up for a new client

Everything about the business lives in `business/`. The code doesn't change.

1. **`business/business.json`**: name, assistant name, greeting, quick-reply buttons, brand colours,
   contact details, lead-form options, and `search_stopwords` (words that are noise for this business,
   such as its own name).
2. **`business/knowledge/*.md`**: the client's information as Markdown. Each `## Heading` becomes one
   searchable section, so give each topic its own heading ("## Parking", "## Cancelling a membership").
   Clear, specific headings make the biggest difference to answer quality.
3. Restart. To keep several clients side by side, copy the folder and set `BUSINESS_DIR=clients/acme` in `.env`.

Workflow tip: check the dashboard's "couldn't answer" list after a week, then write a section for each one.

## Put it on the client's website

Host this app (Render, Railway, Fly.io or a small VPS: `uvicorn app.main:create_app --factory --host 0.0.0.0`),
then add one line to the client's site, before `</body>`:

```html
<script src="https://YOUR-SERVER/static/widget.js" data-api="https://YOUR-SERVER" defer></script>
```

It works on WordPress, Wix (custom code), Squarespace, Shopify or plain HTML. Set `CORS_ORIGINS` in
`.env` to the client's domain. The widget's colours come from `business.json`.

## Before going live for a real client

- Set a strong `ADMIN_PASSWORD` and serve over HTTPS.
- Set `CORS_ORIGINS` to the client's domain(s) instead of `*`.
- The rate limit is per server process and kept in memory, which is fine for one small instance.
- Leads hold personal data (names, emails, phone numbers). Agree with the client how long to keep
  them, and mention the chat in their privacy policy.

## Project layout

```
app/
  main.py        FastAPI routes: /api/chat, /api/leads, /api/admin/*, pages
  responder.py   retrieval + Gemini call + offline fallback
  knowledge.py   Markdown sections + BM25 search
  db.py          SQLite: conversations, messages, leads, stats
  config.py      settings from .env, business.json loader
business/        the client: business.json + knowledge/*.md
static/          widget.js (embeddable chat), demo website, admin dashboard
scripts/         seed_demo.py (sample dashboard data)
tests/           pytest suite
```

## License

MIT, see [LICENSE](LICENSE).

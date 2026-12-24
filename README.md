# SURE Credit Health Engine

A working application behind the deck: it scores a customer's credit file from their own loan data,
explains what is dragging the score, sequences the fixes by points and by rupees, and lets a credit
health desk work the same file from the other side.

Two routes, one API:

- **Customer app** `/` - score, six factors, the 90-day plan, every fix with the date it lands, the
  cash lane, the accounts.
- **Admin console** `/admin` - the twelve-customer book, risk, drivers, fix pipeline, desk view, a
  per-file inspector with working state changes, and the audit trail.

## Stack

| Layer | What it is | Why |
| --- | --- | --- |
| Engine | `engine.py`, stdlib only, unchanged | It is the model. The service imports it; it does not reimplement it. |
| API | FastAPI + psycopg2 | Two scopes, ten endpoints, explicit SQL. |
| Data | Postgres 16, eleven tables | Snapshots and the audit log are append-only, enforced by triggers. |
| UI | React 18 + TypeScript + Vite | One app, two routes. |
| Tests | pytest | The three headline numbers, then the API end to end. |

## Numbers

The model reproduces the deck exactly:

| File | Today | In 90 days |
| --- | --- | --- |
| SF-1043 Nisha Kapoor, thin file | 647 | 717 |
| SF-1041 Aarav Shetty, over-leveraged | 517 | 752 |
| SF-1047 Rahul Mehta, card heavy | 670 | 795 |

`tests/test_numbers.py` asserts all three against the engine, and `tests/test_api.py` asserts them
again through HTTP.

## How a score happens

1. `app/model.py` reads the customer's rows into the dict shape `engine.compute()` expects.
2. The engine returns the score, the six factors, the plan and the fixes.
3. The service appends a `score_snapshot` row, its six `factor_result` rows, a `plan`, and the current
   `fix` and `plan_step` rows.
4. Completing a step writes the fix's modelled effect to the book (card balance, loan rate, disputed
   marks, enquiries, prepayment), then re-scores from the new data. That is why the customer app can
   take SF-1047 from 670 to 795 on screen.

Snapshots and audit rows cannot be updated or deleted: a trigger raises on any `UPDATE` or `DELETE`.

## Scopes

No login in the demo. The role arrives in a header and the server enforces it:

```
X-Role: customer   X-Customer-Id: SF-1043     -> /v1/me/*
X-Role: admin                                  -> /v1/admin/*
```

A customer session can only read and write its own file: asking for another file's step returns 404,
and every admin route returns 403. A real deployment swaps the header for the session cookie or the
bureau token and keeps the same scope checks.

## Endpoints

| Method | Path | Scope | What it does |
| --- | --- | --- | --- |
| GET | `/v1/me/score` | customer | Score, band, range, utilisation, FOIR, risk, snapshot id |
| GET | `/v1/me/factors` | customer | Six factors ranked by points lost |
| GET | `/v1/me/plan` | customer | 90-day plan steps and every fix with landing dates |
| POST | `/v1/me/steps/{id}/complete` | customer | Applies the fix to the book and re-scores |
| GET | `/v1/me/loans` | customer | Card, loans, reported repayment events |
| GET | `/v1/admin/customers` | admin | The book, with aggregate drag, pipeline and desk view |
| GET | `/v1/admin/customers/{id}` | admin | One file in full, with its audit trail |
| PUT | `/v1/admin/fixes/{id}/state` | admin | Move a fix between queued, in progress, landed, stalled |
| GET | `/v1/admin/audit` | admin | The audit log |
| GET | `/health` | - | Liveness |

`/docs` has the generated schema.

## Data model

`customer`, `card`, `loan`, `repayment_event`, `score_snapshot`, `factor_result`, `plan`, `plan_step`,
`fix`, `model_config`, `audit_log`. See `db/schema.sql`.

A disputed late mark is not deleted: `repayment_event.status` moves from `reported` to
`disputed_removed`, so the history survives and the profile stops counting it.

## What is deliberately not built

- **Single React app, not Next.js for the admin.** The deck said Next.js. One Vite app with two routes
  is what shipped.
- **No auth service.** Role comes from a header, as above. No passwords, no sessions, no JWT.
- **No Redis or Celery.** Scoring runs inline; it takes about half a millisecond per file.
- **No bureau integration.** The book is the twelve-customer portfolio in `portfolio.json`.
- **No migrations framework.** `db/schema.sql` plus `scripts/init_db.py`.
- **No mobile layout pass.** The two routes are built for a laptop screen.

## Deploy

`render.yaml` deploys the whole thing to Render's free tier as one Python web service plus a managed
Postgres: no Docker, no card, no Node step (the built front end is committed in `web/dist`). The start
command seeds a fresh database and then serves on Render's port. Step-by-step instructions, including
the by-hand path, are in `DEPLOY.md`.

## Layout

```
app/            FastAPI service (main, model, effects, auth, db, config)
db/schema.sql   eleven tables, indexes, append-only triggers
scripts/        init_db.py - create and seed in one step
engine.py       the scoring model, unchanged
portfolio.json  the twelve-customer book
tests/          number parity and API tests
web/            React + TypeScript front end (src/, dist/)
RUN.md          how to run it locally
DEPLOY.md       how to put it on Render
render.yaml     Blueprint: one Python service plus one Postgres
```

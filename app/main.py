"""SURE credit health engine - HTTP API.

Two scopes:
  customer  - a person sees and works their own file (/v1/me/*)
  admin     - the credit health desk sees the book (/v1/admin/*)

Every score in a response comes from a row written by engine.compute(), never
from a value the client sent.
"""
import datetime
import pathlib
from decimal import Decimal
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from psycopg2.extras import Json

import engine

from . import db, model
from .auth import current_actor, require_admin, require_customer
from .config import CORS_ORIGINS
from .effects import apply_fix

FIX_STATES = ("queued", "in_progress", "landed", "stalled")

app = FastAPI(
    title="SURE Credit Health Engine",
    version="3.0.0",
    description="Score, explain and sequence the fixes that move a customer's credit file.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ------------------------------------------------------------------ payloads
class StepComplete(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


class FixStateChange(BaseModel):
    state: str
    note: Optional[str] = Field(default=None, max_length=500)


# ------------------------------------------------------------------ helpers
def _as_of():
    return datetime.date.today().isoformat()


def _customer_or_404(customer_id):
    c = model.get_customer(customer_id)
    if c is None:
        raise HTTPException(status_code=404, detail="customer not found")
    return c


def _score_payload(customer_id):
    c = _customer_or_404(customer_id)
    snap = model.latest_snapshot(customer_id)
    if snap is None:
        raise HTTPException(status_code=409, detail="no score on file; run the init script")
    plan = model.latest_plan(customer_id)
    risk = model.risk_for(customer_id)
    return {
        "customer": {
            "id": c["id"], "name": c["name"], "city": c["city"], "segment": c["segment"],
            "rm": c["rm"], "product": c["product"], "since": c["since"],
        },
        "score": int(snap["score"]),
        "band_label": snap["band_label"],
        "band": {"low": int(snap["band_low"]), "high": int(snap["band_high"])},
        "utilisation_pct": float(snap["utilisation_pct"]),
        "foir_pct": float(snap["foir_pct"]),
        "total_outstanding": float(snap["total_outstanding"]),
        "drag_total": int(snap["drag_total"]),
        "in90": int(plan["in90_score"]) if plan else None,
        "next_loan_size": float(plan["next_loan_size"]) if plan else 0,
        "next_loan_gain": float(plan["next_loan_gain"]) if plan else 0,
        "premium_bps": int(plan["premium_bps"]) if plan else 0,
        "risk": risk,
        "model_version": snap["model_version"],
        "snapshot_id": int(snap["id"]),
        "computed_at": snap["computed_at"].isoformat(),
    }


def _factors_payload(customer_id):
    snap = model.latest_snapshot(customer_id)
    if snap is None:
        raise HTTPException(status_code=409, detail="no score on file")
    rows = model.snapshot_factors(snap["id"])
    total = sum(int(r["points_lost"]) for r in rows) or 1
    return {
        "score": int(snap["score"]),
        "drag_total": int(snap["drag_total"]),
        "factors": [
            {
                "factor": r["factor"],
                "label": r["label"],
                "points_lost": int(r["points_lost"]),
                "max_points": int(r["max_points"]),
                "state": r["state_note"],
                "plain": r["plain"],
                "rank": int(r["rank"]),
                "share_pct": round(int(r["points_lost"]) * 100.0 / total, 1),
            }
            for r in rows
        ],
    }


def _plan_payload(customer_id):
    plan = model.latest_plan(customer_id)
    if plan is None:
        raise HTTPException(status_code=409, detail="no plan on file")
    as_of = _as_of()
    steps = model.plan_steps(customer_id)
    fx = model.fixes(customer_id)
    return {
        "as_of": as_of,
        "horizon_days": int(plan["horizon_days"]),
        "today": int(plan["today_score"]),
        "in90": int(plan["in90_score"]),
        "next_loan_size": float(plan["next_loan_size"]),
        "next_loan_gain": float(plan["next_loan_gain"]),
        "premium_bps": int(plan["premium_bps"]),
        "steps": [
            {
                "id": s["id"],
                "seq": int(s["seq"]),
                "fix_code": s["fix_code"],
                "title": s["title"],
                "from_score": int(s["from_score"]),
                "to_score": int(s["to_score"]),
                "gain": int(s["gain"]),
                "state": s["state"],
                "lands_from": engine.date_label(as_of, int(s["lands_from_days"])),
                "lands_to": engine.date_label(as_of, int(s["lands_to_days"])),
                "completed_at": s["completed_at"].isoformat() if s["completed_at"] else None,
            }
            for s in steps
        ],
        "fixes": [
            {
                "id": f["id"],
                "fix_code": f["fix_code"],
                "lane": f["lane"],
                "title": f["title"],
                "detail": f["detail"],
                "points": int(f["points"]),
                "points_low": int(f["points_low"]),
                "points_high": int(f["points_high"]),
                "cash_needed": float(f["cash_needed"]),
                "effort": int(f["effort"]),
                "effort_label": f["effort_label"],
                "annual_rupees": float(f["annual_rupees"]),
                "next_loan_rupees": float(f["next_loan_rupees"]),
                "lands_from": engine.date_label(as_of, int(f["lands_from_days"])),
                "lands_to": engine.date_label(as_of, int(f["lands_to_days"])),
                "why": f["why"],
                "state": f["state"],
                "points_per_effort": round(int(f["points"]) / int(f["effort"]), 1),
                "rupees_per_effort": round(float(f["annual_rupees"]) / int(f["effort"])),
            }
            for f in fx
        ],
    }


def _loans_payload(customer_id):
    c = _customer_or_404(customer_id)
    card = db.query_one("SELECT * FROM card WHERE customer_id = %s", (customer_id,))
    loans = db.query(
        "SELECT * FROM loan WHERE customer_id = %s ORDER BY outstanding DESC, id", (customer_id,)
    )
    events = db.query(
        """SELECT * FROM repayment_event WHERE customer_id = %s
           ORDER BY months_ago""",
        (customer_id,),
    )
    loan_rows = []
    for l in loans:
        bench = engine.bench_for({"kind": l["kind"], "benchmark": float(l["benchmark_rate"])})
        loan_rows.append({
            "id": l["id"],
            "kind": l["kind"],
            "outstanding": float(l["outstanding"]),
            "rate": float(l["rate"]),
            "benchmark": bench,
            "spread_bps": engine.rnd((float(l["rate"]) - bench) * 100),
            "months_left": int(l["months"]),
            "emi": float(l["emi"]),
            "annual_excess": round((float(l["rate"]) - bench) / 100 * float(l["outstanding"])),
        })
    return {
        "customer_id": c["id"],
        "card": {
            "id": card["id"],
            "issuer": card["issuer"],
            "limit": float(card["limit_amount"]),
            "outstanding": float(card["outstanding"]),
            "apr": float(card["apr"]),
            "utilisation_pct": round(float(card["outstanding"]) * 100.0 / float(card["limit_amount"]), 1)
            if float(card["limit_amount"]) else 0.0,
        } if card else None,
        "loans": loan_rows,
        "repayment_events": [
            {
                "id": int(e["id"]),
                "months_ago": int(e["months_ago"]),
                "dpd_bucket": e["dpd_bucket"],
                "status": e["status"],
            }
            for e in events
        ],
        "total_outstanding": round(
            sum(r["outstanding"] for r in loan_rows) + (float(card["outstanding"]) if card else 0.0)
        ),
    }


def _audit_entries(customer_id=None, limit=50):
    if customer_id:
        rows = db.query(
            "SELECT * FROM audit_log WHERE entity_id = %s ORDER BY id DESC LIMIT %s",
            (customer_id, limit),
        )
    else:
        rows = db.query("SELECT * FROM audit_log ORDER BY id DESC LIMIT %s", (limit,))
    return [
        {
            "id": int(r["id"]),
            "actor_role": r["actor_role"],
            "actor_id": r["actor_id"],
            "action": r["action"],
            "entity": r["entity"],
            "entity_id": r["entity_id"],
            "payload": r["payload"],
            "created_at": r["created_at"].isoformat(),
        }
        for r in rows
    ]


# ------------------------------------------------------------------- routes
@app.get("/health")
def health():
    db.query_one("SELECT 1 AS ok")
    return {"status": "ok", "model_version": model.MODEL_VERSION, "as_of": _as_of()}


@app.get("/v1/demo/customers")
def demo_customers():
    """Demo-only helper so the customer app can switch between the twelve files."""
    return {"customers": model.list_customers_basic()}


@app.get("/v1/me/score")
def me_score(actor: dict = Depends(current_actor)):
    customer_id = require_customer(actor)
    return _score_payload(customer_id)


@app.get("/v1/me/factors")
def me_factors(actor: dict = Depends(current_actor)):
    customer_id = require_customer(actor)
    return _factors_payload(customer_id)


@app.get("/v1/me/plan")
def me_plan(actor: dict = Depends(current_actor)):
    customer_id = require_customer(actor)
    return _plan_payload(customer_id)


@app.get("/v1/me/loans")
def me_loans(actor: dict = Depends(current_actor)):
    customer_id = require_customer(actor)
    return _loans_payload(customer_id)


@app.post("/v1/me/steps/{step_id}/complete")
def complete_step(step_id: str, body: Optional[StepComplete] = None, actor: dict = Depends(current_actor)):
    customer_id = require_customer(actor)
    step = model.get_step(step_id)
    if step is None or step["customer_id"] != customer_id:
        raise HTTPException(status_code=404, detail="step not found on your file")
    if step["state"] == "done":
        raise HTTPException(status_code=409, detail="step already completed")

    before = _score_payload(customer_id)
    applied = apply_fix(customer_id, step["fix_code"])

    with db.cursor() as cur:
        cur.execute(
            "UPDATE plan_step SET state = 'done', completed_at = now() WHERE id = %s",
            (step_id,),
        )
        cur.execute(
            "UPDATE fix SET state = 'landed', updated_at = now() WHERE customer_id = %s AND fix_code = %s",
            (customer_id, step["fix_code"]),
        )
        cur.execute(
            """INSERT INTO audit_log (actor_role, actor_id, action, entity, entity_id, payload)
               VALUES (%s,%s,'step_complete','plan_step',%s,%s)""",
            (actor["role"], actor["id"], step_id,
             Json({"fix_code": step["fix_code"], "applied": applied["changes"],
                   "note": body.note if body else None})),
        )

    after = model.recompute(customer_id, reason="step_complete", actor=actor)
    score_after = _score_payload(customer_id)
    return {
        "step": {
            "id": step_id,
            "fix_code": step["fix_code"],
            "state": "done",
            "completed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
        "score_before": before["score"],
        "score_after": score_after["score"],
        "in90": score_after["in90"],
        "applied": applied["changes"],
        "snapshot_id": after["snapshot_id"],
    }


@app.get("/v1/admin/customers")
def admin_customers(
    rm: Optional[str] = Query(default=None),
    risk_band: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    actor: dict = Depends(current_actor),
):
    require_admin(actor)
    rows = [model.customer_summary(r["id"]) for r in model.list_customers_basic()]
    if rm:
        rows = [r for r in rows if (r["rm"] or "").lower() == rm.lower()]
    if risk_band:
        rows = [r for r in rows if (r["risk_band"] or "").lower() == risk_band.lower()]
    if q:
        needle = q.lower()
        rows = [r for r in rows if needle in r["name"].lower() or needle in r["id"].lower()]

    drag_by_factor = {}
    for r in rows:
        for factor, pts in r["factor_drag"].items():
            drag_by_factor[factor] = drag_by_factor.get(factor, 0) + pts
    labels = {f[0]: f[1] for f in engine.FACTORS}
    book = {
        "customers": len(rows),
        "total_value_per_year": round(sum(r["value_per_year"] for r in rows)),
        "points_available": sum(r["points_available"] for r in rows),
        "avg_score": round(sum(r["score"] for r in rows) / len(rows), 1) if rows else 0,
        "stalled_fixes": sum(r["stalled_fixes"] for r in rows),
        "drag_by_factor": [
            {"factor": k, "label": labels.get(k, k), "points": v}
            for k, v in sorted(drag_by_factor.items(), key=lambda kv: -kv[1])
        ],
        "pipeline": _pipeline(rows),
        "by_rm": _by_rm(rows),
        "as_of": _as_of(),
    }
    return {"book": book, "customers": rows}


def _pipeline(rows):
    counts = {s: 0 for s in FIX_STATES}
    for r in rows:
        fx = model.fixes(r["id"])
        for f in fx:
            counts[f["state"]] = counts.get(f["state"], 0) + 1
    return counts


def _by_rm(rows):
    out = {}
    for r in rows:
        key = r["rm"] or "Unassigned"
        bucket = out.setdefault(key, {"rm": key, "customers": 0, "value_per_year": 0,
                                      "stalled": 0, "avg_score": 0.0, "_sum": 0})
        bucket["customers"] += 1
        bucket["value_per_year"] += r["value_per_year"]
        bucket["stalled"] += r["stalled_fixes"]
        bucket["_sum"] += r["score"]
    result = []
    for key, b in out.items():
        b["avg_score"] = round(b["_sum"] / b["customers"], 1)
        b["value_per_year"] = round(b["value_per_year"])
        b.pop("_sum")
        result.append(b)
    return sorted(result, key=lambda b: -b["value_per_year"])


@app.get("/v1/admin/customers/{customer_id}")
def admin_customer(customer_id: str, actor: dict = Depends(current_actor)):
    require_admin(actor)
    _customer_or_404(customer_id)
    return {
        "customer": model.customer_summary(customer_id),
        "score": _score_payload(customer_id),
        "factors": _factors_payload(customer_id),
        "plan": _plan_payload(customer_id),
        "loans": _loans_payload(customer_id),
        "audit": _audit_entries(customer_id, limit=20),
    }


@app.put("/v1/admin/fixes/{fix_id}/state")
def admin_fix_state(fix_id: str, body: FixStateChange, actor: dict = Depends(current_actor)):
    require_admin(actor)
    if body.state not in FIX_STATES:
        raise HTTPException(status_code=422, detail="state must be one of %s" % ", ".join(FIX_STATES))
    fix = model.get_fix(fix_id)
    if fix is None:
        raise HTTPException(status_code=404, detail="fix not found")
    before = fix["state"]
    with db.cursor() as cur:
        cur.execute("UPDATE fix SET state = %s, updated_at = now() WHERE id = %s", (body.state, fix_id))
        cur.execute(
            """INSERT INTO audit_log (actor_role, actor_id, action, entity, entity_id, payload)
               VALUES (%s,%s,'fix_state','fix',%s,%s) RETURNING id""",
            (actor["role"], actor["id"], fix_id,
             Json({"from": before, "to": body.state, "note": body.note,
                   "customer_id": fix["customer_id"]})),
        )
        audit_id = cur.fetchone()["id"]
    return {
        "fix": {"id": fix_id, "state": body.state, "previous_state": before},
        "audit_id": int(audit_id),
    }


@app.get("/v1/admin/audit")
def admin_audit(
    customer_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
    actor: dict = Depends(current_actor),
):
    require_admin(actor)
    return {"entries": _audit_entries(customer_id, limit=limit)}


# ------------------------------------------------------- built front end (SPA)
# `npm run build` writes web/dist. When it exists, the API serves the app on
# the same origin, so the demo needs one port and no CORS.
DIST = pathlib.Path(__file__).resolve().parent.parent / "web" / "dist"

if DIST.is_dir():
    if (DIST / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=str(DIST / "assets")), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        candidate = DIST / full_path
        if full_path and candidate.is_file() and DIST in candidate.resolve().parents:
            return FileResponse(candidate)
        return FileResponse(DIST / "index.html")

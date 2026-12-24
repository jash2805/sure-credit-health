"""Domain layer: read a customer's file out of Postgres, run the engine on it,
and persist the result as an append-only snapshot plus the current plan.

engine.py is imported as a pure module and never rewritten here. Everything
this module adds is storage and orchestration around it.
"""
from decimal import Decimal

from psycopg2.extras import Json

import engine

from . import db
from .config import DEFAULT_CUSTOMER_ID

MODEL_VERSION = "v3"


# ------------------------------------------------------------------ helpers
def _num(value, default=0.0):
    if value is None:
        return default
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def _int(value, default=0):
    if value is None:
        return default
    return int(value)


def model_config_row():
    return db.query_one("SELECT version FROM model_config WHERE version = %s", (MODEL_VERSION,)) or {
        "version": MODEL_VERSION
    }


def list_customers_basic():
    return db.query("SELECT id, name, segment, city FROM customer ORDER BY id")


def get_customer(customer_id):
    row = db.query_one("SELECT * FROM customer WHERE id = %s", (customer_id,))
    if row is None:
        return None
    out = dict(row)
    out["income"] = _num(out["income"])
    out["surplus"] = _num(out["surplus"])
    return out


def resolve_customer(customer_id=None):
    """Fall back to the demo customer so a fresh clone always shows a file."""
    cid = customer_id or DEFAULT_CUSTOMER_ID
    if get_customer(cid) is None:
        row = db.query_one("SELECT id FROM customer ORDER BY id LIMIT 1")
        return row["id"] if row else None
    return cid


# ------------------------------------------------------- profile from tables
def load_profile(customer_id):
    """Build the exact dict shape engine.compute() expects, from the tables."""
    c = get_customer(customer_id)
    if c is None:
        raise LookupError(customer_id)

    card = db.query_one("SELECT * FROM card WHERE customer_id = %s", (customer_id,))
    loans = db.query(
        "SELECT * FROM loan WHERE customer_id = %s ORDER BY outstanding DESC, id", (customer_id,)
    )
    events = db.query(
        """SELECT * FROM repayment_event
           WHERE customer_id = %s AND status = 'reported'
           ORDER BY months_ago""",
        (customer_id,),
    )

    buckets = [e["dpd_bucket"] for e in events]
    worst = "none"
    for bucket in ["90+", "61-90", "31-60", "1-30"]:
        if bucket in buckets:
            worst = bucket
            break

    return {
        "income": c["income"],
        "surplus": c["surplus"],
        "cardLimit": _num(card["limit_amount"]) if card else 0.0,
        "cardOutstanding": _num(card["outstanding"]) if card else 0.0,
        "missed": len(events),
        "dpd": worst,
        "lastMiss": min((e["months_ago"] for e in events), default=0),
        "enq": _int(c["enquiries_6m"]),
        "age": _int(c["oldest_account_months"]),
        "newAcc": _int(c["new_accounts_12m"]),
        "err": bool(c["has_reporting_error"]),
        "loans": [
            {
                "kind": l["kind"],
                "outstanding": _num(l["outstanding"]),
                "rate": _num(l["rate"]),
                "months": _int(l["months"]),
                "benchmark": _num(l["benchmark_rate"]),
                "emi": _num(l["emi"]),
            }
            for l in loans
        ],
    }


def ops_state(customer_id):
    c = get_customer(customer_id) or {}
    states = db.query("SELECT state FROM fix WHERE customer_id = %s", (customer_id,))
    return {
        "stalled": sum(1 for s in states if s["state"] == "stalled"),
        "lastContactDays": _int(c.get("last_contact_days")),
    }


# ------------------------------------------------------------- recomputation
def recompute(customer_id, reason="rescore", actor=None):
    """Score the file, append a snapshot, and refresh the plan and fixes."""
    profile = load_profile(customer_id)
    result = engine.compute(profile)
    risk = engine.risk_of(profile, result, ops_state(customer_id))
    actor = actor or {"role": "system", "id": "engine"}

    with db.cursor() as cur:
        cur.execute(
            """INSERT INTO score_snapshot
                 (customer_id, model_version, score, band_label, band_low, band_high,
                  utilisation_pct, foir_pct, total_outstanding, drag_total, reason)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               RETURNING id, computed_at""",
            (
                customer_id,
                MODEL_VERSION,
                result["score"],
                result["band_label"],
                result["band"][0],
                result["band"][1],
                Decimal(str(result["utilisation_pct"])),
                Decimal(str(result["foir_pct"])),
                Decimal(str(result["total_outstanding"])),
                result["drag_total"],
                reason,
            ),
        )
        snapshot_id = cur.fetchone()["id"]

        for rank, f in enumerate(result["factors"], start=1):
            cur.execute(
                """INSERT INTO factor_result
                     (snapshot_id, factor, label, points_lost, max_points, state_note, plain, rank)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                (snapshot_id, f["factor"], f["label"], f["points_lost"], f["max_points"],
                 f["state"], f["plain"], rank),
            )

        cur.execute(
            """INSERT INTO plan
                 (customer_id, snapshot_id, horizon_days, today_score, in90_score,
                  next_loan_size, next_loan_gain, premium_bps)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               RETURNING id""",
            (
                customer_id,
                snapshot_id,
                90,
                result["plan"]["today"],
                result["plan"]["in90"],
                Decimal(str(result["next_loan_size"])),
                Decimal(str(result["next_loan_gain"])),
                result["premium_bps"],
            ),
        )
        plan_id = cur.fetchone()["id"]

        # fixes: keep the desk's workflow state, refresh the numbers
        live_codes = []
        for f in result["plan"]["fixes"]:
            code = f["id"]
            live_codes.append(code)
            cur.execute(
                """INSERT INTO fix
                     (id, customer_id, fix_code, lane, title, detail, points, points_low, points_high,
                      cash_needed, effort, effort_label, annual_rupees, next_loan_rupees,
                      lands_from_days, lands_to_days, why, state)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'queued')
                   ON CONFLICT (id) DO UPDATE SET
                     title = EXCLUDED.title, detail = EXCLUDED.detail,
                     points = EXCLUDED.points, points_low = EXCLUDED.points_low,
                     points_high = EXCLUDED.points_high, cash_needed = EXCLUDED.cash_needed,
                     effort = EXCLUDED.effort, effort_label = EXCLUDED.effort_label,
                     annual_rupees = EXCLUDED.annual_rupees,
                     next_loan_rupees = EXCLUDED.next_loan_rupees,
                     lands_from_days = EXCLUDED.lands_from_days,
                     lands_to_days = EXCLUDED.lands_to_days, why = EXCLUDED.why,
                     updated_at = now()""",
                (
                    "fix:%s:%s" % (customer_id, code), customer_id, code, f["lane"], f["title"],
                    f["detail"], f["points"], f["points_range"][0], f["points_range"][1],
                    Decimal(str(f["cash_needed"])), f["effort"], f["effort_label"],
                    Decimal(str(round(f["rupees"]["annual"]))),
                    Decimal(str(round(f["rupees"]["next_loan"]))),
                    f["lands"][0], f["lands"][1], f["why"],
                ),
            )

        # steps: stable ids so a customer's progress survives a re-score
        for seq, s in enumerate(result["plan"]["steps"], start=1):
            cur.execute(
                """INSERT INTO plan_step
                     (id, plan_id, customer_id, seq, fix_code, title, from_score, to_score,
                      gain, lands_from_days, lands_to_days, state)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'open')
                   ON CONFLICT (id) DO UPDATE SET
                     plan_id = EXCLUDED.plan_id, seq = EXCLUDED.seq, title = EXCLUDED.title,
                     from_score = EXCLUDED.from_score, to_score = EXCLUDED.to_score,
                     gain = EXCLUDED.gain, lands_from_days = EXCLUDED.lands_from_days,
                     lands_to_days = EXCLUDED.lands_to_days""",
                (
                    "step:%s:%s" % (customer_id, s["id"]), plan_id, customer_id, seq, s["id"],
                    s["fix"], s["from"], s["to"], s["gain"], s["lands"][0], s["lands"][1],
                ),
            )

        # fixes and open steps that no longer exist on the file go away;
        # completed steps stay as history.
        cur.execute(
            "DELETE FROM fix WHERE customer_id = %s AND NOT (fix_code = ANY(%s))",
            (customer_id, live_codes),
        )
        cur.execute(
            """DELETE FROM plan_step
               WHERE customer_id = %s AND state = 'open' AND NOT (fix_code = ANY(%s))""",
            (customer_id, live_codes),
        )

        cur.execute(
            """INSERT INTO audit_log (actor_role, actor_id, action, entity, entity_id, payload)
               VALUES (%s,%s,'rescore','customer',%s,%s)""",
            (actor["role"], actor["id"], customer_id,
             Json({
                 "reason": reason,
                 "snapshot_id": snapshot_id,
                 "score": result["score"],
                 "in90": result["plan"]["in90"],
                 "risk": risk["risk"],
             })),
        )

    return {"snapshot_id": snapshot_id, "plan_id": plan_id, "result": result, "risk": risk}


# ------------------------------------------------------------------- readers
def latest_snapshot(customer_id):
    return db.query_one(
        """SELECT * FROM score_snapshot WHERE customer_id = %s
           ORDER BY computed_at DESC, id DESC LIMIT 1""",
        (customer_id,),
    )


def snapshot_factors(snapshot_id):
    return db.query(
        "SELECT * FROM factor_result WHERE snapshot_id = %s ORDER BY rank", (snapshot_id,)
    )


def latest_plan(customer_id):
    return db.query_one(
        "SELECT * FROM plan WHERE customer_id = %s ORDER BY created_at DESC, id DESC LIMIT 1",
        (customer_id,),
    )


def plan_steps(customer_id):
    return db.query(
        "SELECT * FROM plan_step WHERE customer_id = %s ORDER BY seq", (customer_id,)
    )


def fixes(customer_id):
    return db.query(
        "SELECT * FROM fix WHERE customer_id = %s ORDER BY points DESC, lands_from_days", (customer_id,)
    )


def get_fix(fix_id):
    return db.query_one("SELECT * FROM fix WHERE id = %s", (fix_id,))


def get_step(step_id):
    return db.query_one("SELECT * FROM plan_step WHERE id = %s", (step_id,))


def risk_for(customer_id):
    profile = load_profile(customer_id)
    result = engine.compute(profile)
    return engine.risk_of(profile, result, ops_state(customer_id))


def customer_summary(customer_id):
    """One row of the admin book."""
    c = get_customer(customer_id)
    snap = latest_snapshot(customer_id)
    plan = latest_plan(customer_id)
    fx = fixes(customer_id)
    factors = snapshot_factors(snap["id"]) if snap else []
    risk = risk_for(customer_id)
    value = sum(_num(f["annual_rupees"]) for f in fx)
    return {
        "id": c["id"],
        "name": c["name"],
        "city": c["city"],
        "segment": c["segment"],
        "rm": c["rm"],
        "product": c["product"],
        "since": c["since"],
        "last_contact_days": _int(c["last_contact_days"]),
        "score": _int(snap["score"]) if snap else None,
        "in90": _int(plan["in90_score"]) if plan else None,
        "band": snap["band_label"] if snap else None,
        "band_low": _int(snap["band_low"]) if snap else None,
        "band_high": _int(snap["band_high"]) if snap else None,
        "utilisation_pct": _num(snap["utilisation_pct"]) if snap else 0,
        "foir_pct": _num(snap["foir_pct"]) if snap else 0,
        "total_outstanding": _num(snap["total_outstanding"]) if snap else 0,
        "drag_total": _int(snap["drag_total"]) if snap else 0,
        "risk": risk["risk"],
        "risk_band": risk["band"],
        "drivers": risk["drivers"],
        "fix_count": len(fx),
        "open_fixes": sum(1 for f in fx if f["state"] != "landed"),
        "stalled_fixes": sum(1 for f in fx if f["state"] == "stalled"),
        "value_per_year": value,
        "next_loan_gain": _num(plan["next_loan_gain"]) if plan else 0,
        "factor_drag": {f["factor"]: _int(f["points_lost"]) for f in factors},
        "points_available": sum(_int(f["points"]) for f in fx),
        "computed_at": snap["computed_at"].isoformat() if snap else None,
    }

#!/usr/bin/env python3
"""Create the schema and seed the twelve-customer book in one step.

    python3 scripts/init_db.py            # create tables, seed, score every file
    python3 scripts/init_db.py --keep     # keep existing rows (no drop)

Safe to re-run: without --keep it rebuilds the demo schema from schema.sql.
"""
import argparse
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import engine  # noqa: E402  (path set above)

from app import db, model  # noqa: E402
from app.config import DATABASE_URL  # noqa: E402
from psycopg2.extras import Json  # noqa: E402

PORTFOLIO = ROOT / "portfolio.json"
SCHEMA = ROOT / "db" / "schema.sql"


def apply_schema():
    sql = SCHEMA.read_text()
    with db.cursor() as cur:
        cur.execute(sql)


def seed_model_config():
    db.execute(
        """INSERT INTO model_config (version, weights, benchmarks, price_knots)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (version) DO NOTHING""",
        (
            model.MODEL_VERSION,
            Json({f[0]: f[3] for f in engine.FACTORS}),
            Json(engine.BENCH),
            Json(engine.PRICE_KNOTS),
        ),
    )


def seed_customer(c):
    profile = c["profile"]
    ops = c.get("ops", {})
    db.execute(
        """INSERT INTO customer
             (id, name, city, segment, rm, since, product, income, surplus,
              enquiries_6m, oldest_account_months, new_accounts_12m,
              has_reporting_error, last_contact_days)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (id) DO NOTHING""",
        (
            c["id"], c["name"], c.get("city"), c.get("segment"), c.get("rm"),
            c.get("since"), c.get("product"), profile["income"], profile.get("surplus", 0),
            profile.get("enq", 0), profile.get("age", 0), profile.get("newAcc", 0),
            bool(profile.get("err", False)), ops.get("lastContactDays", 0),
        ),
    )

    if profile.get("cardLimit", 0) > 0:
        db.execute(
            """INSERT INTO card (id, customer_id, issuer, limit_amount, outstanding, apr)
               VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING""",
            ("card:%s" % c["id"], c["id"], "SURE partner bank",
             profile["cardLimit"], profile.get("cardOutstanding", 0), engine.CARD_APR),
        )

    for i, l in enumerate(profile["loans"], start=1):
        emi = engine.rnd(engine.emi_for(l["outstanding"], l["rate"], l["months"]))
        db.execute(
            """INSERT INTO loan
                 (id, customer_id, kind, outstanding, rate, months, benchmark_rate, emi)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (id) DO NOTHING""",
            ("loan:%s:%d" % (c["id"], i), c["id"], l["kind"], l["outstanding"], l["rate"],
             l["months"], l.get("benchmark", 0) or 0, emi),
        )

    missed = int(profile.get("missed", 0) or 0)
    for i in range(missed):
        db.execute(
            """INSERT INTO repayment_event (customer_id, months_ago, dpd_bucket, status, note)
               VALUES (%s,%s,%s,'reported',%s)""",
            (c["id"], int(profile.get("lastMiss", 0) or 0) + i * 6,
             profile.get("dpd", "1-30"), "seeded from the bureau extract"),
        )


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--keep", action="store_true", help="do not drop existing tables")
    ap.add_argument("--if-empty", action="store_true",
                    help="skip everything when the book is already seeded")
    args = ap.parse_args(argv)

    print("database: %s" % DATABASE_URL)
    if args.if_empty:
        try:
            row = db.query_one("SELECT count(*) AS n FROM customer")
        except Exception:
            row = None
        if row and row["n"]:
            print("already seeded: %d customers, nothing to do" % row["n"])
            return 0
    if not args.keep:
        apply_schema()
        print("schema: created 11 tables")
    seed_model_config()

    data = json.loads(PORTFOLIO.read_text())
    for c in data["customers"]:
        seed_customer(c)
    print("seeded: %d customers" % len(data["customers"]))

    for c in data["customers"]:
        model.recompute(c["id"], reason="seed", actor={"role": "system", "id": "init_db"})
        for code, state in (c.get("ops", {}).get("states") or {}).items():
            db.execute(
                "UPDATE fix SET state = %s, updated_at = now() WHERE customer_id = %s AND fix_code = %s",
                (state, c["id"], code),
            )

    print()
    print("%-9s %-18s %5s %5s %-9s %4s %-9s %s" % ("id", "name", "now", "90d", "band", "risk", "risk", "drivers"))
    for c in data["customers"]:
        s = model.customer_summary(c["id"])
        print("%-9s %-18s %5d %5d %-9s %4d %-9s %s" % (
            s["id"], s["name"], s["score"], s["in90"], s["band"], s["risk"], s["risk_band"],
            "; ".join(s["drivers"])))
    print()
    print("done. start the API with:  uvicorn app.main:app --reload --port 8000")
    return 0


if __name__ == "__main__":
    sys.exit(main())

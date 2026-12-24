"""Applying a fix to the book.

Each fix in the plan is a modelled change to the customer's file. Completing a
step writes that change to the tables, so the next score is computed from real
data rather than a simulated copy. The formulas come from engine.py so the two
cannot drift.
"""
from decimal import Decimal

import engine

from . import db
from .model import get_customer, load_profile


def _dec(x):
    return Decimal(str(round(float(x), 2)))


def apply_fix(customer_id, fix_code):
    """Write the fix's modelled effect. Returns a description for the audit log."""
    profile = load_profile(customer_id)
    changes = []

    if fix_code == "pay_card":
        card = db.query_one("SELECT * FROM card WHERE customer_id = %s", (customer_id,))
        if card and float(card["limit_amount"]) > 0:
            limit = float(card["limit_amount"])
            outstanding = float(card["outstanding"])
            util = outstanding / limit if limit else 0.0
            if util > 0.10:
                target = 0.30 if util > 0.30 else 0.10
                new = round(target * limit, 2)
                if new < outstanding:
                    db.execute(
                        "UPDATE card SET outstanding = %s, as_of = current_date WHERE id = %s",
                        (_dec(new), card["id"]),
                    )
                    changes.append({"table": "card", "field": "outstanding",
                                    "from": outstanding, "to": new})

    elif fix_code == "refinance":
        for loan in db.query("SELECT * FROM loan WHERE customer_id = %s", (customer_id,)):
            rate = float(loan["rate"])
            bench = engine.bench_for({"kind": loan["kind"], "benchmark": float(loan["benchmark_rate"])})
            if rate > bench + 0.05:
                emi = round(engine.emi_for(float(loan["outstanding"]), bench, int(loan["months"])), 2)
                db.execute(
                    "UPDATE loan SET rate = %s, emi = %s WHERE id = %s",
                    (_dec(bench), _dec(emi), loan["id"]),
                )
                changes.append({"table": "loan", "id": loan["id"], "field": "rate",
                                "from": rate, "to": bench})

    elif fix_code == "dispute":
        rows = db.query(
            """SELECT id FROM repayment_event
               WHERE customer_id = %s AND status = 'reported'""",
            (customer_id,),
        )
        if rows:
            db.execute(
                """UPDATE repayment_event SET status = 'disputed_removed'
                   WHERE customer_id = %s AND status = 'reported'""",
                (customer_id,),
            )
            changes.append({"table": "repayment_event", "field": "status",
                            "from": "reported", "to": "disputed_removed",
                            "rows": len(rows)})

    elif fix_code == "no_new_credit":
        c = get_customer(customer_id)
        before = int(c["enquiries_6m"])
        after = max(0, before - 3)
        if after != before:
            db.execute("UPDATE customer SET enquiries_6m = %s WHERE id = %s", (after, customer_id))
            changes.append({"table": "customer", "field": "enquiries_6m",
                            "from": before, "to": after})

    elif fix_code == "prepay":
        loans = db.query(
            "SELECT * FROM loan WHERE customer_id = %s ORDER BY outstanding DESC LIMIT 1",
            (customer_id,),
        )
        if loans:
            loan = loans[0]
            pay = min(float(loan["outstanding"]), float(profile["surplus"]) * 6)
            if pay > 0:
                new = round(float(loan["outstanding"]) - pay, 2)
                db.execute("UPDATE loan SET outstanding = %s WHERE id = %s",
                           (_dec(new), loan["id"]))
                changes.append({"table": "loan", "id": loan["id"], "field": "outstanding",
                                "from": float(loan["outstanding"]), "to": new})

    # autopay is protective: it stops new damage, it moves no field today.
    return {"fix_code": fix_code, "changes": changes}

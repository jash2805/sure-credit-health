#!/usr/bin/env python3
"""SURE credit health engine - v3 (Python reference implementation).

This is the canonical model. engine.js is a line-for-line port of it and
parity_check.py asserts the two agree on every field for every profile in
portfolio.json. If they ever disagree, the JS is wrong.

CLI
  python3 engine.py --profile all
  python3 engine.py --profile over_leveraged --json
  python3 engine.py --portfolio portfolio.json
  python3 engine.py --portfolio portfolio.json --json
"""
import argparse
import json
import math
import os
import sys

BENCH = {"home": 8.5, "lap": 9.5, "auto": 9.5, "gold": 9.5,
         "education": 11.0, "personal": 14.0, "consumer": 15.0}
SECURED = ["home", "lap", "auto", "gold"]
BAND_WIDTH = 12
CARD_APR = 42.0            # revolving card interest, % a year (assumption)
NEXT_LOAN_TERM = 60        # months
NEXT_LOAN_BASE = 9.5       # best-rate benchmark, % a year
PRICE_KNOTS = [(300, 450), (550, 320), (600, 240), (650, 170),
               (700, 95), (750, 35), (800, 0), (900, 0)]
EFFORT = {"pay_card": 2, "refinance": 4, "dispute": 1,
          "no_new_credit": 1, "prepay": 3, "autopay": 1}
EFFORT_LABEL = {1: "Low", 2: "Medium", 3: "Medium", 4: "High"}


def rnd(x):
    return int(math.floor(x + 0.5))


def clamp(x, a, b):
    return a if x < a else (b if x > b else x)


def pct1(x):
    return rnd(x * 10) / 10.0


def emi_for(P, rate, months):
    if P <= 0 or months <= 0:
        return 0.0
    r = rate / 1200.0
    if r == 0:
        return P / months
    f = (1 + r) ** months
    return P * r * f / (f - 1)


def bench_for(l):
    b = l.get("benchmark") or 0
    return b if b > 0 else BENCH.get(l["kind"], 14.0)


def total_outstanding(p):
    return p.get("cardOutstanding", 0) + sum(l["outstanding"] for l in p["loans"])


def util_of(p):
    return p["cardOutstanding"] / p["cardLimit"] if p["cardLimit"] > 0 else 0.0


def emi_total(p):
    return sum(l["emi"] for l in p["loans"])


def fmt(n):
    neg = n < 0
    s = str(rnd(abs(n)))
    if len(s) <= 3:
        return ("-" if neg else "") + s
    head, tail, parts = s[:-3], s[-3:], []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def trim(x):
    return str(rnd(x * 10) / 10.0)


def clone_p(p):
    q = dict(p)
    q["loans"] = [dict(l) for l in p["loans"]]
    return q


# ------------------------------------------------------------------ factors
def pen_payment(p):
    if p["missed"] <= 0:
        return {"pts": 0, "note": "No missed payments reported in the last 24 months."}
    pen = min(150, 30 * p["missed"])
    pen += {"1-30": 12, "31-60": 35, "61-90": 60, "90+": 90}.get(p["dpd"], 12)
    if p["lastMiss"] <= 6:
        pen += 45
    elif p["lastMiss"] <= 12:
        pen += 25
    elif p["lastMiss"] <= 24:
        pen += 10
    pen = min(pen, 300)
    return {"pts": pen, "note": "%d missed payment(s) in 24 months, worst bucket %s, most recent %d months ago."
            % (p["missed"], p["dpd"], p["lastMiss"])}


def pen_util(p):
    if p["cardLimit"] <= 0:
        return {"pts": 0, "note": "No credit card reported."}
    u = util_of(p)
    if u <= 0.10:
        pen = 0
    elif u <= 0.30:
        pen = 25
    elif u <= 0.50:
        pen = 55
    elif u <= 0.75:
        pen = 95
    elif u <= 0.90:
        pen = 120
    else:
        pen = 150
    return {"pts": pen, "note": "Card utilisation %d%% of ₹%s limit." % (rnd(u * 100), fmt(p["cardLimit"]))}


def pen_exposure(p):
    annual = p["income"] * 12
    if annual <= 0:
        return {"pts": 0, "note": "Income not supplied."}
    ratio = total_outstanding(p) / annual
    if ratio <= 0.5:
        pen = 0
    elif ratio <= 1.0:
        pen = 20
    elif ratio <= 1.5:
        pen = 40
    elif ratio <= 2.5:
        pen = 65
    elif ratio <= 3.5:
        pen = 85
    else:
        pen = 100
    return {"pts": pen, "note": "Total outstanding is %.1fx annual net income." % ratio}


def pen_age(p):
    m = p["age"]
    if m >= 84:
        pen = 0
    elif m >= 60:
        pen = 15
    elif m >= 36:
        pen = 30
    elif m >= 24:
        pen = 45
    elif m >= 12:
        pen = 60
    else:
        pen = 80
    return {"pts": pen, "note": "Oldest account is %d months old." % m}


def pen_enq(p):
    n = p["enq"]
    if n <= 1:
        pen = 0
    elif n == 2:
        pen = 8
    elif n == 3:
        pen = 16
    elif n == 4:
        pen = 26
    elif n == 5:
        pen = 38
    else:
        pen = min(60, 50 + 5 * (n - 6))
    return {"pts": pen, "note": "%d credit enquiry(ies) in the last 6 months." % n}


def pen_mix(p):
    secured = any(l["kind"] in SECURED for l in p["loans"])
    unsecured = any(l["kind"] not in SECURED for l in p["loans"])
    if p["cardLimit"] > 0:
        unsecured = True
    if secured and unsecured:
        return {"pts": 0, "note": "Both secured and unsecured credit reported."}
    if secured or unsecured:
        return {"pts": 20, "note": "Only one kind of credit reported."}
    return {"pts": 40, "note": "No active credit reported."}


FACTORS = [
    ("payment_history", "Payment history", pen_payment, 300,
     "Your record of paying on time. It carries more weight than anything else on the file."),
    ("utilisation", "Card utilisation", pen_util, 150,
     "How much of your card limit you are using at the statement date, not how much you spend."),
    ("exposure", "Outstanding exposure", pen_exposure, 100,
     "Everything you owe, measured against a year of take-home income."),
    ("credit_age", "Age of credit", pen_age, 80,
     "How long your oldest account has been open and reported."),
    ("enquiries", "New credit enquiries", pen_enq, 60,
     "Lenders see every application you make, approved or not."),
    ("credit_mix", "Credit mix", pen_mix, 40,
     "Whether you have handled both secured and unsecured credit."),
]


def score_of(p):
    return clamp(900 - sum(f[2](p)["pts"] for f in FACTORS), 300, 900)


def band_label(s):
    if s >= 800:
        return "Excellent"
    if s >= 750:
        return "Good"
    if s >= 700:
        return "Fair"
    if s >= 650:
        return "Weak"
    return "Poor"


def overpayment(p):
    out = []
    for l in p["loans"]:
        b = bench_for(l)
        spread = l["rate"] - b
        if spread > 0.05:
            out.append({"kind": l["kind"], "rate": l["rate"], "benchmark": b,
                        "spread_bps": rnd(spread * 100), "outstanding": l["outstanding"],
                        "annual_excess": spread / 100 * l["outstanding"],
                        "refi_emi": emi_for(l["outstanding"], b, l["months"]), "emi": l["emi"]})
    out.sort(key=lambda x: -x["annual_excess"])
    return out


# ------------------------------------------------- price of the next rupee
def premium_bps(score):
    score = clamp(score, 300, 900)
    for i in range(1, len(PRICE_KNOTS)):
        a, b = PRICE_KNOTS[i - 1], PRICE_KNOTS[i]
        if score <= b[0]:
            t = (score - a[0]) / (b[0] - a[0])
            return a[1] + t * (b[1] - a[1])
    return 0.0


def rate_for(score):
    return NEXT_LOAN_BASE + premium_bps(score) / 100.0


def next_loan_value(from_score, to_score, size, months=NEXT_LOAN_TERM):
    if size <= 0 or to_score <= from_score:
        return 0.0
    e1 = emi_for(size, rate_for(from_score), months)
    e2 = emi_for(size, rate_for(to_score), months)
    return (e1 - e2) * months


def next_loan_size(p):
    big = max([l["outstanding"] for l in p["loans"]] or [0])
    return max(500000, big)


def interest_over(P, rate, months):
    if P <= 0 or months <= 0:
        return 0.0
    return emi_for(P, rate, months) * months - P


# -------------------------------------------------------------------- fixes
def ensure_emi(p):
    if all(isinstance(l.get("emi"), (int, float)) and l["emi"] > 0 for l in p["loans"]):
        return p
    return with_emi(p)


def fixes_for(p):
    p = ensure_emi(p)
    base = score_of(p)
    fixes = []
    u = util_of(p)
    nls = next_loan_size(p)

    if p["cardLimit"] > 0 and u > 0.10:
        target = 0.30 if u > 0.30 else 0.10
        need = max(0.0, p["cardOutstanding"] - target * p["cardLimit"])
        q = clone_p(p)
        q["cardOutstanding"] = target * p["cardLimit"]
        gain = score_of(q) - base
        part_u = (u + target) / 2
        qp = clone_p(p)
        qp["cardOutstanding"] = part_u * p["cardLimit"]
        gain_lo = score_of(qp) - base
        if gain > 0:
            annual = need * CARD_APR / 100
            fixes.append({
                "id": "pay_card", "lane": "score", "flag": "aligned",
                "title": "Bring card utilisation to %d%%" % rnd(target * 100),
                "detail": "Pay ₹%s off the revolving balance, or spread the payment across the statement date so the reported balance stays under the line." % fmt(need),
                "points": gain, "points_range": [min(gain_lo, gain), gain],
                "range_note": "Range is half the balance cleared to the full target, both reported at the same bureau cycle.",
                "cash_needed": need, "target_util": target, "lands": [15, 45],
                "lands_note": "Next statement date, then the lender's bureau reporting cycle.",
                "effort": EFFORT["pay_card"],
                "why": "The single biggest lever on this file and the one you control fastest.",
                "rupees": {"annual": annual, "next_loan": next_loan_value(base, base + gain, nls),
                           "headline": "₹%s a year in card interest" % fmt(annual),
                           "note": "At the %s%% a year a revolving balance costs, on the amount you clear." % CARD_APR},
            })

    over = overpayment(p)
    if over:
        annual_total = sum(o["annual_excess"] for o in over)
        emi_saved = sum(o["emi"] - o["refi_emi"] for o in over)
        out_total = sum(o["outstanding"] for o in over)
        top = over[0]
        q2 = clone_p(p)
        for l in q2["loans"]:
            b2 = bench_for(l)
            if l["rate"] > b2:
                l["rate"] = b2
                l["emi"] = emi_for(l["outstanding"], b2, l["months"])
        chained = clone_p(q2)
        chained["cardOutstanding"] = max(0.0, chained["cardOutstanding"] - emi_saved * 6)
        gain_chained = score_of(chained) - base
        half = clone_p(p)
        for l in half["loans"]:
            b3 = bench_for(l)
            if l["rate"] > b3:
                mid = (l["rate"] + b3) / 2
                l["emi"] = emi_for(l["outstanding"], mid, l["months"])
        half["cardOutstanding"] = max(0.0, half["cardOutstanding"] - (emi_saved * 6) / 2)
        gain_half = score_of(half) - base
        n = len(over)
        fixes.append({
            "id": "refinance", "lane": "cash", "flag": "captured",
            "title": "Reprice %s at benchmark" % (("the %s loan" % top["kind"]) if n == 1 else "%d loans" % n),
            "detail": "₹%s outstanding is priced above its benchmark. %s saves ₹%s a month in EMI and ₹%s a year in interest."
                      % (fmt(out_total),
                         ("Moving it to %s%%" % trim(top["benchmark"])) if n == 1 else ("Moving them to %s%% or better" % trim(top["benchmark"])),
                         fmt(emi_saved), fmt(annual_total)),
            "points": 0, "points_range": [0, 0],
            "range_note": "Repricing moves no factor on its own. The score arrives only if the freed EMI goes into the card balance, and that gain is counted on the card fix so it is never counted twice.",
            "funds": "pay_card", "chained_points": gain_chained, "half_points": gain_half,
            "cash_needed": 0, "lands": [30, 60],
            "lands_note": "Loan closes and re-books, then the next bureau refresh.",
            "effort": EFFORT["refinance"],
            "why": "The largest cash item on the file. It pays nothing in points by itself, which is the trap most borrowers fall into.",
            "rupees": {"annual": annual_total, "next_loan": 0,
                       "headline": "₹%s a year in interest" % fmt(annual_total),
                       "note": "₹%s a month off the EMI, on %s of balance." % (fmt(emi_saved), fmt(out_total))},
        })

    if p["missed"] > 0 and p["err"]:
        q3 = clone_p(p)
        q3["missed"], q3["dpd"], q3["lastMiss"] = 0, "none", 0
        gain3 = score_of(q3) - base
        q3p = clone_p(p)
        q3p["missed"] = max(0, p["missed"] - 1)
        gain3lo = score_of(q3p) - base
        fixes.append({
            "id": "dispute", "lane": "score", "flag": "aligned",
            "title": "Dispute the late payment mark",
            "detail": "If the entry is genuinely wrong, raise it with the lender and the bureau. RBI requires resolution in 30 days.",
            "points": gain3, "points_range": [max(0, min(gain3lo, gain3)), gain3],
            "range_note": "Range is one mark removed to every mark removed. A dispute can land either way.",
            "cash_needed": 0, "lands": [15, 30],
            "lands_note": "Lender has 21 days, bureau 9, under the RBI framework.",
            "effort": EFFORT["dispute"],
            "why": "Cheapest points on the file if the mark is not yours: no cash, one form, a statutory clock.",
            "rupees": {"annual": 0, "next_loan": next_loan_value(base, base + gain3, nls),
                       "headline": "₹%s on your next loan" % fmt(next_loan_value(base, base + gain3, nls)),
                       "note": "A file that prices %d points better pays a lower rate on the next rupee borrowed." % gain3},
        })

    if p["enq"] >= 3:
        q4 = clone_p(p)
        q4["enq"] = max(0, p["enq"] - 3)
        gain4 = score_of(q4) - base
        q4p = clone_p(p)
        q4p["enq"] = max(0, p["enq"] - 2)
        gain4lo = score_of(q4p) - base
        if gain4 > 0:
            fixes.append({
                "id": "no_new_credit", "lane": "score", "flag": "aligned",
                "title": "No new credit applications for 6 months",
                "detail": "Let the recent enquiries age out before the next application.",
                "points": gain4, "points_range": [max(0, min(gain4lo, gain4)), gain4],
                "range_note": "Range is two enquiries ageing out to three.",
                "cash_needed": 0, "lands": [150, 180],
                "lands_note": "Enquiries stop counting as they pass six months.",
                "effort": EFFORT["no_new_credit"],
                "why": "Costs nothing but patience. It is the fix most borrowers break first.",
                "rupees": {"annual": 0, "next_loan": next_loan_value(base, base + gain4, nls),
                           "headline": "₹%s on your next loan" % fmt(next_loan_value(base, base + gain4, nls)),
                           "note": "Protects the file while the other fixes land."},
            })

    if p["surplus"] > 0 and p["loans"]:
        bi = 0
        for j in range(1, len(p["loans"])):
            if p["loans"][j]["outstanding"] > p["loans"][bi]["outstanding"]:
                bi = j
        pay = min(p["loans"][bi]["outstanding"], p["surplus"] * 6)
        q5 = clone_p(p)
        q5["loans"][bi]["outstanding"] -= pay
        gain5 = score_of(q5) - base
        q5p = clone_p(p)
        q5p["loans"][bi]["outstanding"] -= pay * 0.6
        gain5lo = score_of(q5p) - base
        lend = p["loans"][bi]
        int_saved = interest_over(lend["outstanding"], lend["rate"], lend["months"]) - \
            interest_over(lend["outstanding"] - pay, lend["rate"], lend["months"])
        if gain5 > 0:
            fixes.append({
                "id": "prepay", "lane": "score", "flag": "aligned",
                "title": "Prepay ₹%s on the %s loan over 6 months" % (fmt(pay), lend["kind"]),
                "detail": "Cuts total exposure and the interest that accrues on it.",
                "points": gain5, "points_range": [max(0, min(gain5lo, gain5)), gain5],
                "range_note": "Range is 60% of the prepayment to the full amount.",
                "cash_needed": pay, "lands": [45, 90],
                "lands_note": "Shows after the lender reports the reduced balance.",
                "effort": EFFORT["prepay"],
                "why": "Uses surplus you already have. Slower than the card, but it cuts the interest too.",
                "rupees": {"annual": int_saved / 2, "next_loan": next_loan_value(base, base + gain5, nls),
                           "headline": "₹%s of interest" % fmt(int_saved),
                           "note": "Total interest removed over the %d months left on the loan." % lend["months"]},
            })

    if p["missed"] > 0:
        fixes.append({
            "id": "autopay", "lane": "protective", "flag": "aligned",
            "title": "Put every EMI and card bill on auto-debit",
            "detail": "Stops new damage. Existing marks age out after 24 months.",
            "points": 0, "points_range": [0, 0],
            "range_note": "Protective, not a points gain today.",
            "cash_needed": 0, "lands": [0, 0],
            "lands_note": "Protective, not a points gain today.",
            "effort": EFFORT["autopay"],
            "why": "One mandate per account. It protects every other fix on this page.",
            "rupees": {"annual": 0, "next_loan": 0, "headline": "No new late marks",
                       "note": "A single missed EMI costs 30 to 90 points and a late fee on top."},
        })

    fixes.sort(key=lambda f: (-f["points"], -f["rupees"]["annual"], f["lands"][0]))
    for f in fixes:
        f["effort_label"] = EFFORT_LABEL[f["effort"]]
        f["per_effort"] = pct1(f["points"] / f["effort"])
        f["cash_per_effort"] = rnd(f["rupees"]["annual"] / f["effort"])
    return fixes


# --------------------------------------------------------------------- plan
def plan_for(p, horizon=90):
    base = score_of(p)
    fixes = fixes_for(p)
    running = clone_p(p)
    running_score = base
    steps = []
    ordered = sorted(fixes, key=lambda f: (-f["points"], f["lands"][0]))
    for f in ordered:
        if f["lands"][0] > horizon:
            continue
        if f["id"] == "pay_card" and p["cardOutstanding"] > 0:
            running["cardOutstanding"] = min(running["cardOutstanding"], f.get("target_util", 0.30) * p["cardLimit"])
        elif f["id"] == "refinance":
            for l in running["loans"]:
                b = bench_for(l)
                if l["rate"] > b:
                    l["emi"] = emi_for(l["outstanding"], b, l["months"])
                    l["rate"] = b
        elif f["id"] == "dispute":
            running["missed"], running["dpd"], running["lastMiss"] = 0, "none", 0
        ns = score_of(running)
        if ns > running_score:
            steps.append({"id": f["id"], "fix": f["title"], "from": running_score,
                          "to": ns, "lands": f["lands"], "gain": ns - running_score})
            running_score = ns
    return {"today": base, "in90": running_score, "steps": steps, "fixes": fixes}


# ------------------------------------------------------------------ compute
def compute(p):
    p = ensure_emi(p)
    rows = []
    for f in FACTORS:
        r = f[2](p)
        rows.append({"factor": f[0], "label": f[1], "points_lost": r["pts"],
                     "max_points": f[3], "state": r["note"], "plain": f[4]})
    rows.sort(key=lambda x: -x["points_lost"])
    s = score_of(p)
    plan = plan_for(p, 90)
    nls = next_loan_size(p)
    return {
        "score": s,
        "band": [max(300, s - BAND_WIDTH), min(900, s + BAND_WIDTH)],
        "band_label": band_label(s),
        "factors": rows,
        "drag_total": sum(r["points_lost"] for r in rows),
        "utilisation_pct": pct1(util_of(p) * 100),
        "foir_pct": pct1(emi_total(p) / p["income"] * 100 if p["income"] > 0 else 0),
        "total_outstanding": total_outstanding(p),
        "overpayment": overpayment(p),
        "plan": plan,
        "next_loan_size": nls,
        "premium_bps": rnd(premium_bps(s)),
        "next_loan_gain": next_loan_value(s, plan["in90"], nls),
    }


def risk_of(p, r, ops=None):
    ops = ops or {}
    s = 0.0
    drivers = []
    gap = 750 - r["score"]
    if gap > 0:
        s += min(40, gap / 5.0)
    u = util_of(p)
    if u >= 0.90:
        s += 16
        drivers.append("utilisation %d%%" % rnd(u * 100))
    elif u >= 0.75:
        s += 10
        drivers.append("utilisation %d%%" % rnd(u * 100))
    elif u >= 0.50:
        s += 4
    ph = 0
    for f in r["factors"]:
        if f["factor"] == "payment_history":
            ph = f["points_lost"]
    if ph >= 100:
        s += 14
        drivers.append("late marks costing %d pts" % ph)
    elif ph >= 50:
        s += 8
        drivers.append("late marks costing %d pts" % ph)
    elif ph > 0:
        s += 4
    if r["foir_pct"] >= 50:
        s += 8
        drivers.append("FOIR %s%%" % r["foir_pct"])
    elif r["foir_pct"] >= 40:
        s += 4
    delta = r["plan"]["in90"] - r["score"]
    if delta <= 0 and r["score"] < 700:
        s += 6
        drivers.append("no score movement modelled")
    elif 0 < delta < 15:
        s += 3
    stalled = ops.get("stalled", 0)
    if stalled > 0:
        s += min(15, 5 * stalled)
        drivers.append("%d stalled fix%s" % (stalled, "" if stalled == 1 else "es"))
    lcd = ops.get("lastContactDays", 0) or 0
    if lcd >= 30:
        s += 6
        drivers.append("no contact in %d days" % lcd)
    elif lcd >= 14:
        s += 3
    s = int(clamp(round(s), 0, 100))
    band = "Critical" if s >= 65 else "High" if s >= 45 else "Watch" if s >= 28 else "Healthy"
    return {"risk": s, "band": band, "drivers": drivers[:3]}


# -------------------------------------------------------------------- dates
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def date_label(iso, days):
    if days is None:
        return "-"
    import datetime
    d = datetime.date.fromisoformat(iso) + datetime.timedelta(days=days)
    return "%d %s %d" % (d.day, MONTHS[d.month - 1], d.year)


# -------------------------------------------------------------------- seeds
DEMO = {
    "thin_file": {
        "name": "Nisha Kapoor", "descriptor": "Thin file", "id": "SF-1043",
        "city": "Thane", "segment": "Self-employed", "since": "2025-08",
        "profile": {"income": 55000, "surplus": 6000, "cardLimit": 60000, "cardOutstanding": 42000,
                    "missed": 1, "dpd": "1-30", "lastMiss": 9, "enq": 4, "age": 26, "newAcc": 2, "err": False,
                    "loans": [{"kind": "personal", "outstanding": 250000, "rate": 16.5, "months": 36, "benchmark": 0}]}},
    "over_leveraged": {
        "name": "Aarav Shetty", "descriptor": "Over-leveraged", "id": "SF-1041",
        "city": "Mumbai", "segment": "Salaried", "since": "2024-11",
        "profile": {"income": 150000, "surplus": 12000, "cardLimit": 300000, "cardOutstanding": 246000,
                    "missed": 2, "dpd": "31-60", "lastMiss": 4, "enq": 5, "age": 94, "newAcc": 2, "err": True,
                    "loans": [{"kind": "home", "outstanding": 4500000, "rate": 9.9, "months": 240, "benchmark": 0},
                              {"kind": "personal", "outstanding": 600000, "rate": 18.0, "months": 48, "benchmark": 0},
                              {"kind": "auto", "outstanding": 400000, "rate": 11.2, "months": 36, "benchmark": 0}]}},
    "card_heavy": {
        "name": "Rahul Mehta", "descriptor": "Card heavy", "id": "SF-1047",
        "city": "Pune", "segment": "Salaried", "since": "2024-02",
        "profile": {"income": 85000, "surplus": 8000, "cardLimit": 400000, "cardOutstanding": 372000,
                    "missed": 0, "dpd": "none", "lastMiss": 0, "enq": 1, "age": 72, "newAcc": 1, "err": False,
                    "loans": [{"kind": "lap", "outstanding": 1500000, "rate": 11.75, "months": 120, "benchmark": 0}]}},
}


def with_emi(p):
    q = dict(p)
    q["loans"] = []
    for l in p["loans"]:
        l2 = dict(l)
        l2["emi"] = rnd(emi_for(l["outstanding"], l["rate"], l["months"]))
        q["loans"].append(l2)
    return q


def demo_profiles():
    return {k: with_emi(v["profile"]) for k, v in DEMO.items()}


def load_portfolio(path):
    with open(path) as fh:
        data = json.load(fh)
    for c in data["customers"]:
        c["profile"] = with_emi(c["profile"])
    return data


def summarise(key, p):
    r = compute(p)
    return {"key": key, "score": r["score"], "in90": r["plan"]["in90"], "band": r["band_label"],
            "drag": r["drag_total"], "util": r["utilisation_pct"], "foir": r["foir_pct"],
            "fixes": [{"id": f["id"], "points": f["points"], "range": f["points_range"],
                       "annual": rnd(f["rupees"]["annual"]), "next_loan": rnd(f["rupees"]["next_loan"]),
                       "effort": f["effort"]} for f in r["plan"]["fixes"]],
            "steps": [[s["id"], s["from"], s["to"]] for s in r["plan"]["steps"]]}


def main(argv=None):
    ap = argparse.ArgumentParser(description="SURE credit health engine v3")
    ap.add_argument("--profile", default="all", help="all | thin_file | over_leveraged | card_heavy")
    ap.add_argument("--portfolio", help="path to portfolio.json")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--as-of", default="2026-12-24", help="date to schedule landing dates from")
    args = ap.parse_args(argv)

    if args.portfolio:
        data = load_portfolio(args.portfolio)
        out = []
        for c in data["customers"]:
            r = compute(c["profile"])
            ops = dict(c.get("ops", {}))
            ops["stalled"] = sum(1 for v in ops.get("states", {}).values() if v == "stalled")
            risk = risk_of(c["profile"], r, ops)
            out.append({"id": c["id"], "name": c["name"], "rm": c.get("rm"), "score": r["score"],
                        "in90": r["plan"]["in90"], "band": r["band_label"], "risk": risk["risk"],
                        "risk_band": risk["band"], "drivers": risk["drivers"],
                        "refi_annual": rnd(sum(o["annual_excess"] for o in r["overpayment"])),
                        "fixes": [f["id"] for f in r["plan"]["fixes"]]})
        if args.json:
            print(json.dumps(out, indent=2))
        else:
            print("%-9s %-18s %5s %5s %-8s %4s %-8s %s" % ("id", "name", "now", "90d", "band", "risk", "risk", "drivers"))
            for o in out:
                print("%-9s %-18s %5d %5d %-8s %4d %-8s %s" % (o["id"], o["name"], o["score"], o["in90"],
                      o["band"], o["risk"], o["risk_band"], "; ".join(o["drivers"])))
        return 0

    profs = demo_profiles()
    keys = list(profs) if args.profile == "all" else [args.profile]
    if args.json:
        print(json.dumps({k: summarise(k, profs[k]) for k in keys}, indent=2))
        return 0

    for k in keys:
        p = profs[k]
        r = compute(p)
        print("\n%s (%s)  %d -> %d  %s" % (DEMO[k]["name"], k, r["score"], r["plan"]["in90"], r["band_label"]))
        print("  score range %d to %d | utilisation %s%% | FOIR %s%% | outstanding ₹%s"
              % (r["band"][0], r["band"][1], r["utilisation_pct"], r["foir_pct"], fmt(r["total_outstanding"])))
        print("  drag: " + ", ".join("%s %d" % (f["label"], f["points_lost"]) for f in r["factors"]))
        for f in r["plan"]["fixes"]:
            print("  - %-14s %+4d pts (%d-%d)  %-6s  lands %s  | %s"
                  % (f["id"], f["points"], f["points_range"][0], f["points_range"][1], f["effort_label"],
                     date_label(args.as_of, f["lands"][1]), f["rupees"]["headline"]))
        for s in r["plan"]["steps"]:
            print("    step %s: %d -> %d" % (s["id"], s["from"], s["to"]))
        print("  90-day score %d, next-loan value ₹%s on ₹%s"
              % (r["plan"]["in90"], fmt(r["next_loan_gain"]), fmt(r["next_loan_size"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())

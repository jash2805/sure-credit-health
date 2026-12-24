"""End-to-end API tests against a real Postgres, seeded from portfolio.json."""
import os

import psycopg2
import pytest
from fastapi.testclient import TestClient

from app.main import app

CUSTOMER = {"X-Role": "customer", "X-Customer-Id": "SF-1043"}
ADMIN = {"X-Role": "admin"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_customer_score_is_the_deck_number(client):
    r = client.get("/v1/me/score", headers=CUSTOMER)
    assert r.status_code == 200
    body = r.json()
    assert body["customer"]["id"] == "SF-1043"
    assert body["score"] == 647
    assert body["band_label"] == "Poor"
    assert body["band"] == {"low": 635, "high": 659}
    assert body["in90"] == 717


def test_factors_are_six_and_ranked(client):
    r = client.get("/v1/me/factors", headers=CUSTOMER)
    assert r.status_code == 200
    factors = r.json()["factors"]
    assert len(factors) == 6
    points = [f["points_lost"] for f in factors]
    assert points == sorted(points, reverse=True)
    assert sum(points) == r.json()["drag_total"]


def test_plan_carries_steps_fixes_and_dates(client):
    r = client.get("/v1/me/plan", headers=CUSTOMER)
    assert r.status_code == 200
    body = r.json()
    assert body["today"] == 647 and body["in90"] == 717
    assert body["steps"][0]["fix_code"] == "pay_card"
    assert body["steps"][0]["gain"] == 70
    codes = {f["fix_code"] for f in body["fixes"]}
    assert "pay_card" in codes and "refinance" in codes
    for f in body["fixes"]:
        assert f["lands_from"] and f["lands_to"]


def test_loans_endpoint(client):
    r = client.get("/v1/me/loans", headers=CUSTOMER)
    assert r.status_code == 200
    body = r.json()
    assert body["card"]["limit"] == 60000
    assert len(body["loans"]) == 1
    assert body["loans"][0]["kind"] == "personal"


def test_customer_cannot_reach_admin(client):
    assert client.get("/v1/admin/customers", headers=CUSTOMER).status_code == 403
    assert client.get("/v1/admin/audit", headers=CUSTOMER).status_code == 403
    assert client.put("/v1/admin/fixes/fix:SF-1043:pay_card/state",
                      json={"state": "landed"}, headers=CUSTOMER).status_code == 403


def test_customer_cannot_touch_another_file(client):
    other = {"X-Role": "customer", "X-Customer-Id": "SF-1041"}
    r = client.get("/v1/me/score", headers=other)
    assert r.status_code == 200 and r.json()["customer"]["id"] == "SF-1041"
    r = client.post("/v1/me/steps/step:SF-1043:pay_card/complete", headers=other)
    assert r.status_code == 404


def test_admin_book(client):
    r = client.get("/v1/admin/customers", headers=ADMIN)
    assert r.status_code == 200
    body = r.json()
    assert body["book"]["customers"] == 12
    assert len(body["customers"]) == 12
    ids = {c["id"]: c for c in body["customers"]}
    assert ids["SF-1041"]["score"] == 517 and ids["SF-1041"]["in90"] == 752
    assert ids["SF-1047"]["score"] == 670 and ids["SF-1047"]["in90"] == 795
    assert len(body["book"]["drag_by_factor"]) == 6
    assert set(body["book"]["pipeline"]) == {"queued", "in_progress", "landed", "stalled"}


def test_admin_customer_detail(client):
    r = client.get("/v1/admin/customers/SF-1041", headers=ADMIN)
    assert r.status_code == 200
    body = r.json()
    assert body["score"]["score"] == 517
    assert len(body["factors"]["factors"]) == 6
    assert body["customer"]["risk_band"] == "Critical"
    assert body["audit"], "the seed write should be in the audit trail"


def test_admin_moves_a_fix_state_and_audits_it(client):
    fix_id = "fix:SF-1042:refinance"
    r = client.put("/v1/admin/fixes/%s/state" % fix_id,
                   json={"state": "stalled", "note": "Lender has not replied"}, headers=ADMIN)
    assert r.status_code == 200
    assert r.json()["fix"]["state"] == "stalled"
    audit = client.get("/v1/admin/audit", headers=ADMIN).json()["entries"]
    assert audit[0]["action"] == "fix_state"
    assert audit[0]["payload"]["to"] == "stalled"
    assert client.put("/v1/admin/fixes/%s/state" % fix_id, json={"state": "queued"},
                      headers=ADMIN).status_code == 200


def test_snapshots_are_append_only(client):
    with psycopg2.connect(os.environ["DATABASE_URL"]) as conn:
        with conn.cursor() as cur:
            with pytest.raises(psycopg2.errors.RaiseException):
                cur.execute("UPDATE score_snapshot SET score = 900")


def test_completing_the_card_step_moves_the_score(client):
    """Mutates data, so it runs last: completing pay_card on SF-1047 must take
    the file from 670 to 795, exactly as the plan models it."""
    headers = {"X-Role": "customer", "X-Customer-Id": "SF-1047"}
    before = client.get("/v1/me/score", headers=headers).json()
    assert before["score"] == 670

    r = client.post("/v1/me/steps/step:SF-1047:pay_card/complete", headers=headers)
    assert r.status_code == 200
    body = r.json()
    assert body["score_before"] == 670
    assert body["score_after"] == 795
    assert body["applied"], "the fix should have written a change to the book"

    after = client.get("/v1/me/score", headers=headers).json()
    assert after["score"] == 795
    assert client.post("/v1/me/steps/step:SF-1047:pay_card/complete",
                       headers=headers).status_code == 409

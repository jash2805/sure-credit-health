import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api";
import { bandTone, dateShort, money, moneyShort, pct, riskTone } from "../format";
import type { FactorsPayload, LoansPayload, PlanPayload, ScorePayload } from "../types";

interface Bundle {
  score: ScorePayload;
  factors: FactorsPayload;
  plan: PlanPayload;
  loans: LoansPayload;
}

const DEFAULT_CUSTOMER = "SF-1043";

export default function CustomerApp() {
  const [params, setParams] = useSearchParams();
  const customerId = params.get("customer") ?? DEFAULT_CUSTOMER;
  const [customers, setCustomers] = useState<{ id: string; name: string }[]>([]);
  const [bundle, setBundle] = useState<Bundle | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  useEffect(() => {
    api.demoCustomers().then((r) => setCustomers(r.customers)).catch(() => setCustomers([]));
  }, []);

  const load = useCallback(async (id: string) => {
    setError(null);
    try {
      const [score, factors, plan, loans] = await Promise.all([
        api.score(id),
        api.factors(id),
        api.plan(id),
        api.loans(id),
      ]);
      setBundle({ score, factors, plan, loans });
    } catch (err) {
      setBundle(null);
      setError(err instanceof Error ? err.message : "Could not load your file");
    }
  }, []);

  useEffect(() => {
    setBundle(null);
    void load(customerId);
  }, [customerId, load]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 4200);
    return () => clearTimeout(t);
  }, [toast]);

  const completeStep = async (stepId: string) => {
    setBusy(stepId);
    try {
      const res = await api.completeStep(customerId, stepId);
      await load(customerId);
      setToast(`Step applied: ${res.score_before} to ${res.score_after} on this file.`);
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Could not complete that step");
    } finally {
      setBusy(null);
    }
  };

  const cashLane = useMemo(
    () =>
      (bundle?.plan.fixes ?? [])
        .filter((f) => f.annual_rupees > 0)
        .sort((a, b) => b.rupees_per_effort - a.rupees_per_effort),
    [bundle],
  );

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="mark">SURE</span>
          <span className="sub">Credit health</span>
        </div>
        <div className="spacer" />
        <label className="picker">
          File
          <select
            value={customerId}
            onChange={(e) => setParams({ customer: e.target.value })}
            aria-label="Customer file"
          >
            {customers.length === 0 && <option value={customerId}>{customerId}</option>}
            {customers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.id} · {c.name}
              </option>
            ))}
          </select>
        </label>
        <span className="chip">Customer view</span>
        <Link className="navlink" to="/admin">
          Admin console
        </Link>
      </header>

      <main className="page">
        {error && (
          <div className="error">
            Could not reach the API: {error}. Start the service on port 8000 and this page will
            fill in.
          </div>
        )}

        {!bundle && !error && <div className="loading">Loading the file…</div>}

        {bundle && (
          <>
            <div className="hero">
              <section className="card">
                <div className="eyebrow">Your score today</div>
                <div className="scorebox">
                  <div className="scorebig num">{bundle.score.score}</div>
                  <div className="scoremeta">
                    <span className={`chip ${bandTone(bundle.score.band_label)}`}>
                      {bundle.score.band_label}
                    </span>
                    <span className="small muted">
                      Model range {bundle.score.band.low} to {bundle.score.band.high}
                    </span>
                  </div>
                  <div className="rangebar">
                    <div className="track">
                      <span
                        className="fill"
                        style={{ left: 0, width: `${((bundle.score.score - 300) / 600) * 100}%` }}
                      />
                      <span
                        className="band"
                        style={{
                          left: `${((bundle.score.band.low - 300) / 600) * 100}%`,
                          width: `${((bundle.score.band.high - bundle.score.band.low) / 600) * 100}%`,
                        }}
                      />
                    </div>
                    <div className="ticks">
                      <span>300</span>
                      <span>600</span>
                      <span>900</span>
                    </div>
                  </div>
                  <div className="arrow">
                    <span className="small muted">Where it moves to</span>
                    <span className="to num">{bundle.score.in90 ?? "—"}</span>
                    <span className="gain num">
                      +{Math.max(0, (bundle.score.in90 ?? bundle.score.score) - bundle.score.score)} in
                      90 days
                    </span>
                  </div>
                </div>
              </section>

              <section className="card">
                <div className="card-head">
                  <h2>{bundle.score.customer.name}</h2>
                  <span className="note">
                    {bundle.score.customer.segment} · {bundle.score.customer.city} · since{" "}
                    {bundle.score.customer.since}
                  </span>
                </div>
                <div className="statgrid">
                  <div className="stat">
                    <div className="k">Card utilisation</div>
                    <div className="v num">
                      {pct(bundle.score.utilisation_pct, 0)}{" "}
                      <small>of {moneyShort(bundle.loans.card?.limit ?? 0)} limit</small>
                    </div>
                  </div>
                  <div className="stat">
                    <div className="k">FOIR</div>
                    <div className="v num">
                      {pct(bundle.score.foir_pct, 0)} <small>of take-home income</small>
                    </div>
                  </div>
                  <div className="stat">
                    <div className="k">Total outstanding</div>
                    <div className="v num">{money(bundle.score.total_outstanding)}</div>
                  </div>
                  <div className="stat">
                    <div className="k">Points lost on the file</div>
                    <div className="v num">
                      {bundle.score.drag_total} <small>across six factors</small>
                    </div>
                  </div>
                </div>
              </section>

              <section className="card">
                <div className="card-head">
                  <h2>What this is worth</h2>
                  <span className={`chip ${riskTone(bundle.score.risk.band)}`}>
                    Risk {bundle.score.risk.band}
                  </span>
                </div>
                <div className="stat">
                  <div className="k">Interest saved on the next loan of {moneyShort(bundle.score.next_loan_size)}</div>
                  <div className="v num">{money(bundle.score.next_loan_gain)}</div>
                </div>
                <div className="stat" style={{ marginTop: 12 }}>
                  <div className="k">Rate premium today</div>
                  <div className="v num">
                    {bundle.score.premium_bps} <small>bps over the best rate</small>
                  </div>
                </div>
                <div className="small muted" style={{ marginTop: 12 }}>
                  Modelled, not promised. The bureau refresh decides.
                </div>
              </section>
            </div>

            <div className="grid two" style={{ marginTop: 18 }}>
              <section className="card">
                <div className="card-head">
                  <h2>What is holding your score down</h2>
                  <span className="note">Six factors, ranked by points lost</span>
                </div>
                <table>
                  <thead>
                    <tr>
                      <th style={{ width: "30%" }}>Factor</th>
                      <th>On your file</th>
                      <th className="right" style={{ width: 90 }}>Points</th>
                      <th style={{ width: 110 }}>Share</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bundle.factors.factors.map((f) => (
                      <tr key={f.factor}>
                        <td>
                          <div style={{ fontWeight: 550 }}>{f.label}</div>
                          <div className="small muted">{f.plain}</div>
                        </td>
                        <td className="small">{f.state}</td>
                        <td className="right num">
                          −{f.points_lost}
                          <span className="muted small"> / {f.max_points}</span>
                        </td>
                        <td>
                          <div className={`bar ${f.points_lost > 80 ? "red" : f.points_lost > 30 ? "amber" : ""}`}>
                            <span style={{ width: `${Math.min(100, (f.points_lost / 300) * 100)}%` }} />
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>

              <section className="card">
                <div className="card-head">
                  <h2>Your 90-day plan</h2>
                  <span className="note">By points, then by how soon it lands</span>
                </div>
                <div className="steps">
                  {bundle.plan.steps.length === 0 && (
                    <div className="small muted">No step lands inside 90 days on this file.</div>
                  )}
                  {bundle.plan.steps.map((s) => (
                    <div key={s.id} className={`step ${s.state === "done" ? "done" : ""}`}>
                      <div className="idx">{s.state === "done" ? "✓" : s.seq}</div>
                      <div>
                        <div className="title">{s.title}</div>
                        <div className="small muted">
                          Lands {s.lands_from} to {s.lands_to}
                        </div>
                      </div>
                      <div className="delta num">
                        {s.from_score} → {s.to_score}
                      </div>
                      <button
                        className="btn sm"
                        disabled={s.state === "done" || busy === s.id}
                        onClick={() => void completeStep(s.id)}
                      >
                        {s.state === "done" ? "Done" : busy === s.id ? "Applying…" : "Mark done"}
                      </button>
                    </div>
                  ))}
                </div>
                <div className="small muted" style={{ marginTop: 10 }}>
                  Marking a step done writes the change to the file and re-scores it. Today{" "}
                  {bundle.plan.today}, plan {bundle.plan.in90}.
                </div>
              </section>
            </div>

            <section className="card" style={{ marginTop: 18 }}>
              <div className="card-head">
                <h2>Your fixes</h2>
                <span className="note">Points, the date it lands, and what it is worth</span>
              </div>
              {bundle.plan.fixes.map((f) => (
                <div className="fix" key={f.id}>
                  <div className="fix-top">
                    <span className="chip lane">{f.lane}</span>
                    <span className="t">{f.title}</span>
                    <span className="pts num">
                      {f.points > 0
                        ? `+${f.points} pts`
                        : f.lane === "cash"
                          ? "pays in cash"
                          : "protective"}
                      {f.points_high > f.points_low && (
                        <span className="muted small"> ({f.points_low}–{f.points_high})</span>
                      )}
                    </span>
                  </div>
                  <div className="detail">{f.detail}</div>
                  <div className="meta">
                    <span className="chip">Lands {f.lands_from} to {f.lands_to}</span>
                    <span className="chip">Effort {f.effort_label}</span>
                    {f.cash_needed > 0 && <span className="chip">Cash {money(f.cash_needed)}</span>}
                    <span className="chip">{f.state.replace("_", " ")}</span>
                    {f.annual_rupees > 0 && (
                      <span className="chip good">{money(f.annual_rupees)} a year</span>
                    )}
                  </div>
                  <div className="why">{f.why}</div>
                </div>
              ))}
            </section>

            <div className="grid two" style={{ marginTop: 18 }}>
              <section className="card">
                <div className="card-head">
                  <h2>Cash lane</h2>
                  <span className="note">By rupees per unit of effort</span>
                </div>
                <table>
                  <thead>
                    <tr>
                      <th>Fix</th>
                      <th className="right">A year</th>
                      <th className="right">Effort</th>
                      <th className="right">Per effort</th>
                    </tr>
                  </thead>
                  <tbody>
                    {cashLane.map((f) => (
                      <tr key={f.id}>
                        <td>{f.title}</td>
                        <td className="right num">{money(f.annual_rupees)}</td>
                        <td className="right">{f.effort_label}</td>
                        <td className="right num">{money(f.rupees_per_effort)}</td>
                      </tr>
                    ))}
                    {cashLane.length === 0 && (
                      <tr>
                        <td colSpan={4} className="muted small">
                          No cash item on this file.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </section>

              <section className="card">
                <div className="card-head">
                  <h2>Your accounts</h2>
                  <span className="note">Reported balance and price against benchmark</span>
                </div>
                <table>
                  <thead>
                    <tr>
                      <th>Account</th>
                      <th className="right">Outstanding</th>
                      <th className="right">Rate</th>
                      <th className="right">Benchmark</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bundle.loans.card && (
                      <tr>
                        <td>
                          Card · {moneyShort(bundle.loans.card.limit)} limit
                          <div className="small muted">
                            {pct(bundle.loans.card.utilisation_pct, 0)} used
                          </div>
                        </td>
                        <td className="right num">{money(bundle.loans.card.outstanding)}</td>
                        <td className="right num">{pct(bundle.loans.card.apr, 1)}</td>
                        <td className="right muted">revolving</td>
                      </tr>
                    )}
                    {bundle.loans.loans.map((l) => (
                      <tr key={l.id}>
                        <td>
                          {l.kind}
                          <div className="small muted">
                            {l.months_left} months left · EMI {money(l.emi)}
                          </div>
                        </td>
                        <td className="right num">{money(l.outstanding)}</td>
                        <td className="right num">{pct(l.rate, 2)}</td>
                        <td className="right num">
                          {pct(l.benchmark, 2)}
                          {l.spread_bps > 5 && (
                            <div className="small" style={{ color: "var(--red)" }}>
                              +{l.spread_bps} bps
                            </div>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            </div>

            <div className="footnote">
              <span>Model {bundle.score.model_version}</span>
              <span>Snapshot {bundle.score.snapshot_id}</span>
              <span>Computed {dateShort(bundle.score.computed_at)}</span>
              <span>Modelled, not promised.</span>
            </div>
          </>
        )}
      </main>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}

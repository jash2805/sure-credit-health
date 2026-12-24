import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api";
import { bandTone, dateTimeShort, money, moneyShort, pct, riskTone, stateLabel } from "../format";
import type { AdminDetailPayload, AdminListPayload, FixState, CustomerSummary } from "../types";

type SortKey = "risk" | "value" | "score" | "points" | "contact";

const STATES: FixState[] = ["queued", "in_progress", "landed", "stalled"];

export default function AdminConsole() {
  const [list, setList] = useState<AdminListPayload | null>(null);
  const [detail, setDetail] = useState<AdminDetailPayload | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [rm, setRm] = useState<string>("all");
  const [risk, setRisk] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<SortKey>("risk");
  const [toast, setToast] = useState<string | null>(null);

  const loadList = useCallback(async () => {
    try {
      const data = await api.adminCustomers();
      setList(data);
      setSelected((prev) => prev ?? data.customers[0]?.id ?? null);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the book");
    }
  }, []);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  useEffect(() => {
    if (!selected) return;
    let live = true;
    api
      .adminCustomer(selected)
      .then((d) => live && setDetail(d))
      .catch((err) => live && setError(err instanceof Error ? err.message : "Could not load the file"));
    return () => {
      live = false;
    };
  }, [selected]);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(t);
  }, [toast]);

  const rows = useMemo(() => {
    if (!list) return [];
    let out = [...list.customers];
    if (rm !== "all") out = out.filter((c) => (c.rm ?? "") === rm);
    if (risk !== "all") out = out.filter((c) => c.risk_band === risk);
    if (query.trim()) {
      const q = query.trim().toLowerCase();
      out = out.filter(
        (c) =>
          c.name.toLowerCase().includes(q) ||
          c.id.toLowerCase().includes(q) ||
          (c.drivers ?? []).join(" ").toLowerCase().includes(q),
      );
    }
    const cmp: Record<SortKey, (a: CustomerSummary, b: CustomerSummary) => number> = {
      risk: (a, b) => b.risk - a.risk,
      value: (a, b) => b.value_per_year - a.value_per_year,
      score: (a, b) => a.score - b.score,
      points: (a, b) => b.points_available - a.points_available,
      contact: (a, b) => b.last_contact_days - a.last_contact_days,
    };
    return out.sort(cmp[sort]);
  }, [list, rm, risk, query, sort]);

  const setFixState = async (fixId: string, state: FixState) => {
    try {
      const res = await api.setFixState(fixId, state);
      setToast(`${fixId.split(":").slice(2).join(":")} moved ${stateLabel(res.fix.previous_state)} to ${stateLabel(state)}`);
      if (selected) setDetail(await api.adminCustomer(selected));
      await loadList();
    } catch (err) {
      setToast(err instanceof Error ? err.message : "Could not move that fix");
    }
  };

  const book = list?.book;

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">
          <span className="mark">SURE</span>
          <span className="sub">Credit health console</span>
        </div>
        <span className="chip internal">Internal</span>
        <div className="spacer" />
        {book && (
          <span className="small muted">
            {book.customers} files · as of {book.as_of}
          </span>
        )}
        <Link className="navlink" to="/">
          Customer view
        </Link>
      </header>

      <main className="page">
        {error && <div className="error">Could not reach the API: {error}</div>}
        {!list && !error && <div className="loading">Loading the book…</div>}

        {book && (
          <>
            <div className="bookstrip">
              <div className="card tight">
                <div className="k small muted">Files on the book</div>
                <div className="v num" style={{ fontSize: 24, fontWeight: 600 }}>
                  {book.customers}
                </div>
              </div>
              <div className="card tight">
                <div className="k small muted">Average score</div>
                <div className="v num" style={{ fontSize: 24, fontWeight: 600 }}>
                  {book.avg_score}
                </div>
              </div>
              <div className="card tight">
                <div className="k small muted">Points available</div>
                <div className="v num" style={{ fontSize: 24, fontWeight: 600 }}>
                  {book.points_available}
                </div>
              </div>
              <div className="card tight">
                <div className="k small muted">Interest at stake a year</div>
                <div className="v num" style={{ fontSize: 24, fontWeight: 600 }}>
                  {moneyShort(book.total_value_per_year)}
                </div>
              </div>
              <div className="card tight">
                <div className="k small muted">Stalled fixes</div>
                <div className="v num" style={{ fontSize: 24, fontWeight: 600, color: "var(--red)" }}>
                  {book.stalled_fixes}
                </div>
              </div>
            </div>

            <div className="toolbar" style={{ marginTop: 18 }}>
              <input
                className="btn"
                style={{ minWidth: 220, padding: "7px 11px", cursor: "text" }}
                placeholder="Search name, id or driver"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
              <select className="state" style={{ padding: "7px 9px" }} value={rm} onChange={(e) => setRm(e.target.value)}>
                <option value="all">All RMs</option>
                {[...new Set(list?.customers.map((c) => c.rm ?? ""))].filter(Boolean).map((name) => (
                  <option key={name} value={name as string}>
                    {name}
                  </option>
                ))}
              </select>
              <select
                className="state"
                style={{ padding: "7px 9px" }}
                value={risk}
                onChange={(e) => setRisk(e.target.value)}
              >
                <option value="all">All risk bands</option>
                {["Critical", "High", "Watch", "Healthy"].map((b) => (
                  <option key={b} value={b}>
                    {b}
                  </option>
                ))}
              </select>
              <div className="grow" />
              <span className="small muted">Sort</span>
              <div className="seg">
                {(
                  [
                    ["risk", "Risk"],
                    ["value", "Value at stake"],
                    ["score", "Score"],
                    ["points", "Points available"],
                    ["contact", "Last contact"],
                  ] as [SortKey, string][]
                ).map(([key, label]) => (
                  <button
                    key={key}
                    className={sort === key ? "active" : ""}
                    onClick={() => setSort(key)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <div className="grid" style={{ gridTemplateColumns: "1.6fr 1fr", alignItems: "start" }}>
              <section className="card" style={{ padding: "16px 18px" }}>
                <div className="card-head">
                  <h2>Customer book</h2>
                  <span className="note">Click a row to work the file</span>
                </div>
                <table className="booktable">
                  <colgroup>
                    <col style={{ width: "24%" }} />
                    <col style={{ width: "10%" }} />
                    <col style={{ width: "15%" }} />
                    <col style={{ width: "26%" }} />
                    <col style={{ width: "12%" }} />
                    <col style={{ width: "13%" }} />
                  </colgroup>
                  <thead>
                    <tr>
                      <th>Customer</th>
                      <th className="right">Score</th>
                      <th>Risk</th>
                      <th>Why it is flagged</th>
                      <th className="right">Value/yr</th>
                      <th>RM</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((c) => (
                      <tr
                        key={c.id}
                        className={c.id === selected ? "selected" : ""}
                        onClick={() => setSelected(c.id)}
                      >
                        <td className="name">
                          {c.name}{" "}
                          <span className={`chip ${bandTone(c.band)}`}>{c.band}</span>
                          <div className="small muted">
                            {c.id} · {c.segment}
                          </div>
                        </td>
                        <td className="right num nowrap">
                          {c.score}
                          <div className="small" style={{ color: "var(--teal)" }}>
                            → {c.in90}
                          </div>
                        </td>
                        <td>
                          <span className={`chip ${riskTone(c.risk_band)}`}>
                            {c.risk_band} {c.risk}
                          </span>
                          {c.stalled_fixes > 0 && (
                            <div className="small" style={{ color: "var(--red)" }}>
                              {c.stalled_fixes} stalled of {c.fix_count}
                            </div>
                          )}
                        </td>
                        <td className="why">{c.drivers.length ? c.drivers.join("; ") : "\u2014"}</td>
                        <td className="right num nowrap">{moneyShort(c.value_per_year)}</td>
                        <td className="small nowrap">{c.rm}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>

              <aside className="card inspector">
                {!detail && <div className="loading">Select a file.</div>}
                {detail && (
                  <>
                    <div className="card-head">
                      <h2>{detail.customer.name}</h2>
                      <span className={`chip ${riskTone(detail.customer.risk_band)}`}>
                        Risk {detail.customer.risk_band} · {detail.customer.risk}
                      </span>
                    </div>
                    <div className="kv">
                      <span className="k">File</span>
                      <span>
                        {detail.customer.id} · {detail.customer.product}
                      </span>
                      <span className="k">Score</span>
                      <span className="num">
                        {detail.customer.score} → {detail.customer.in90}{" "}
                        <span className={`chip ${bandTone(detail.customer.band)}`}>
                          {detail.customer.band}
                        </span>
                      </span>
                      <span className="k">Utilisation</span>
                      <span className="num">{pct(detail.customer.utilisation_pct, 0)}</span>
                      <span className="k">FOIR</span>
                      <span className="num">{pct(detail.customer.foir_pct, 0)}</span>
                      <span className="k">Outstanding</span>
                      <span className="num">{money(detail.customer.total_outstanding)}</span>
                      <span className="k">RM</span>
                      <span>
                        {detail.customer.rm} · last contact {detail.customer.last_contact_days} days ago
                      </span>
                    </div>

                    <div className="eyebrow" style={{ marginTop: 16 }}>
                      Fixes on the file
                    </div>
                    <table style={{ marginTop: 6 }}>
                      <tbody>
                        {detail.plan.fixes.map((f) => (
                          <tr key={f.id}>
                            <td>
                              <div style={{ fontWeight: 550 }}>{f.title}</div>
                              <div className="small muted">
                                +{f.points} pts · {moneyShort(f.annual_rupees)} a year · lands{" "}
                                {f.lands_to}
                              </div>
                            </td>
                            <td className="right" style={{ width: 112 }}>
                              <select
                                className="state"
                                value={f.state}
                                onChange={(e) => void setFixState(f.id, e.target.value as FixState)}
                              >
                                {STATES.map((s) => (
                                  <option key={s} value={s}>
                                    {stateLabel(s)}
                                  </option>
                                ))}
                              </select>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>

                    <div className="eyebrow" style={{ marginTop: 16 }}>
                      Plan steps
                    </div>
                    <ol className="small" style={{ paddingLeft: 18, margin: "6px 0 0" }}>
                      {detail.plan.steps.map((s) => (
                        <li key={s.id}>
                          {s.title} · {s.from_score} → {s.to_score}{" "}
                          <span className="muted">({stateLabel(s.state)})</span>
                        </li>
                      ))}
                    </ol>

                    <div className="eyebrow" style={{ marginTop: 16 }}>
                      Audit trail
                    </div>
                    <ul className="audit">
                      {detail.audit.slice(0, 6).map((a) => (
                        <li key={a.id}>
                          <div>
                            <strong>{stateLabel(a.action)}</strong> · {a.entity_id}
                          </div>
                          <div className="who">
                            {a.actor_role} · {dateTimeShort(a.created_at)}
                          </div>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </aside>
            </div>

            <div className="grid three" style={{ marginTop: 18 }}>
              <section className="card">
                <div className="card-head">
                  <h2>Where the book loses points</h2>
                  <span className="note">Total penalty points by factor</span>
                </div>
                {book.drag_by_factor.map((f) => (
                  <div key={f.factor} style={{ marginBottom: 10 }}>
                    <div className="small" style={{ display: "flex", justifyContent: "space-between" }}>
                      <span>{f.label}</span>
                      <span className="num">{f.points}</span>
                    </div>
                    <div className="bar" style={{ marginTop: 4 }}>
                      <span
                        style={{
                          width: `${(f.points / Math.max(...book.drag_by_factor.map((x) => x.points))) * 100}%`,
                        }}
                      />
                    </div>
                  </div>
                ))}
              </section>

              <section className="card">
                <div className="card-head">
                  <h2>Fix pipeline</h2>
                  <span className="note">Every fix on every file</span>
                </div>
                <table>
                  <tbody>
                    {STATES.map((s) => (
                      <tr key={s}>
                        <td style={{ textTransform: "capitalize" }}>{stateLabel(s)}</td>
                        <td className="right num">{book.pipeline[s] ?? 0}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>

              <section className="card">
                <div className="card-head">
                  <h2>Desk view</h2>
                  <span className="note">Book by relationship manager</span>
                </div>
                <table>
                  <thead>
                    <tr>
                      <th>RM</th>
                      <th className="right">Files</th>
                      <th className="right">Avg score</th>
                      <th className="right">Value / yr</th>
                    </tr>
                  </thead>
                  <tbody>
                    {book.by_rm.map((r) => (
                      <tr key={r.rm}>
                        <td>
                          {r.rm}
                          {r.stalled > 0 && (
                            <div className="small" style={{ color: "var(--red)" }}>
                              {r.stalled} stalled
                            </div>
                          )}
                        </td>
                        <td className="right num">{r.customers}</td>
                        <td className="right num">{r.avg_score}</td>
                        <td className="right num">{moneyShort(r.value_per_year)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            </div>

            <div className="footnote">
              <span>Interest at stake is modelled, not booked revenue and not commission.</span>
              <span>Scores come from the same engine that scores the customer app.</span>
            </div>
          </>
        )}
      </main>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}

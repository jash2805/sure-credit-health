export interface CustomerRef {
  id: string;
  name: string;
  city?: string;
  segment?: string;
  rm?: string;
  product?: string;
  since?: string;
}

export interface Risk {
  risk: number;
  band: string;
  drivers: string[];
}

export interface ScorePayload {
  customer: CustomerRef;
  score: number;
  band_label: string;
  band: { low: number; high: number };
  utilisation_pct: number;
  foir_pct: number;
  total_outstanding: number;
  drag_total: number;
  in90: number | null;
  next_loan_size: number;
  next_loan_gain: number;
  premium_bps: number;
  risk: Risk;
  model_version: string;
  snapshot_id: number;
  computed_at: string;
}

export interface Factor {
  factor: string;
  label: string;
  points_lost: number;
  max_points: number;
  state: string;
  plain: string;
  rank: number;
  share_pct: number;
}

export interface FactorsPayload {
  score: number;
  drag_total: number;
  factors: Factor[];
}

export type FixState = "queued" | "in_progress" | "landed" | "stalled";

export interface Fix {
  id: string;
  fix_code: string;
  lane: "score" | "cash" | "protective";
  title: string;
  detail: string;
  points: number;
  points_low: number;
  points_high: number;
  cash_needed: number;
  effort: number;
  effort_label: string;
  annual_rupees: number;
  next_loan_rupees: number;
  lands_from: string;
  lands_to: string;
  why: string;
  state: FixState;
  points_per_effort: number;
  rupees_per_effort: number;
}

export interface PlanStep {
  id: string;
  seq: number;
  fix_code: string;
  title: string;
  from_score: number;
  to_score: number;
  gain: number;
  state: "open" | "done";
  lands_from: string;
  lands_to: string;
  completed_at: string | null;
}

export interface PlanPayload {
  as_of: string;
  horizon_days: number;
  today: number;
  in90: number;
  next_loan_size: number;
  next_loan_gain: number;
  premium_bps: number;
  steps: PlanStep[];
  fixes: Fix[];
}

export interface LoansPayload {
  customer_id: string;
  card: {
    id: string;
    issuer: string | null;
    limit: number;
    outstanding: number;
    apr: number;
    utilisation_pct: number;
  } | null;
  loans: {
    id: string;
    kind: string;
    outstanding: number;
    rate: number;
    benchmark: number;
    spread_bps: number;
    months_left: number;
    emi: number;
    annual_excess: number;
  }[];
  repayment_events: {
    id: number;
    months_ago: number;
    dpd_bucket: string;
    status: string;
  }[];
  total_outstanding: number;
}

export interface CustomerSummary {
  id: string;
  name: string;
  city: string | null;
  segment: string | null;
  rm: string | null;
  product: string | null;
  since: string | null;
  last_contact_days: number;
  score: number;
  in90: number;
  band: string;
  band_low: number;
  band_high: number;
  utilisation_pct: number;
  foir_pct: number;
  total_outstanding: number;
  drag_total: number;
  risk: number;
  risk_band: string;
  drivers: string[];
  fix_count: number;
  open_fixes: number;
  stalled_fixes: number;
  value_per_year: number;
  next_loan_gain: number;
  factor_drag: Record<string, number>;
  points_available: number;
  computed_at: string;
}

export interface Book {
  customers: number;
  total_value_per_year: number;
  points_available: number;
  avg_score: number;
  stalled_fixes: number;
  drag_by_factor: { factor: string; label: string; points: number }[];
  pipeline: Record<string, number>;
  by_rm: { rm: string; customers: number; value_per_year: number; stalled: number; avg_score: number }[];
  as_of: string;
}

export interface AuditEntry {
  id: number;
  actor_role: string;
  actor_id: string;
  action: string;
  entity: string;
  entity_id: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface AdminListPayload {
  book: Book;
  customers: CustomerSummary[];
}

export interface AdminDetailPayload {
  customer: CustomerSummary;
  score: ScorePayload;
  factors: FactorsPayload;
  plan: PlanPayload;
  loans: LoansPayload;
  audit: AuditEntry[];
}

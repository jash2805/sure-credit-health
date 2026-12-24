import type {
  AdminDetailPayload,
  AdminListPayload,
  AuditEntry,
  FactorsPayload,
  LoansPayload,
  PlanPayload,
  ScorePayload,
} from "./types";

const BASE = (import.meta.env.VITE_API_BASE as string | undefined) ?? "";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(
  path: string,
  opts: { role: "customer" | "admin"; customerId?: string; method?: string; body?: unknown },
): Promise<T> {
  const headers: Record<string, string> = { "X-Role": opts.role };
  if (opts.customerId) headers["X-Customer-Id"] = opts.customerId;
  if (opts.body !== undefined) headers["Content-Type"] = "application/json";

  const res = await fetch(`${BASE}${path}`, {
    method: opts.method ?? "GET",
    headers,
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const payload = await res.json();
      detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail);
    } catch {
      /* keep statusText */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

export const api = {
  health: () => request<{ status: string; model_version: string }>("/health", { role: "customer" }),

  demoCustomers: () =>
    request<{ customers: { id: string; name: string; segment: string; city: string }[] }>(
      "/v1/demo/customers",
      { role: "customer" },
    ),

  score: (customerId: string) =>
    request<ScorePayload>("/v1/me/score", { role: "customer", customerId }),

  factors: (customerId: string) =>
    request<FactorsPayload>("/v1/me/factors", { role: "customer", customerId }),

  plan: (customerId: string) =>
    request<PlanPayload>("/v1/me/plan", { role: "customer", customerId }),

  loans: (customerId: string) =>
    request<LoansPayload>("/v1/me/loans", { role: "customer", customerId }),

  completeStep: (customerId: string, stepId: string) =>
    request<{
      step: { id: string; fix_code: string; state: string };
      score_before: number;
      score_after: number;
      in90: number;
      applied: { table: string; field: string; from: number; to: number }[];
      snapshot_id: number;
    }>(`/v1/me/steps/${encodeURIComponent(stepId)}/complete`, {
      role: "customer",
      customerId,
      method: "POST",
      body: {},
    }),

  adminCustomers: () => request<AdminListPayload>("/v1/admin/customers", { role: "admin" }),

  adminCustomer: (customerId: string) =>
    request<AdminDetailPayload>(`/v1/admin/customers/${customerId}`, { role: "admin" }),

  setFixState: (fixId: string, state: string, note?: string) =>
    request<{ fix: { id: string; state: string; previous_state: string }; audit_id: number }>(
      `/v1/admin/fixes/${encodeURIComponent(fixId)}/state`,
      { role: "admin", method: "PUT", body: { state, note } },
    ),

  audit: (limit = 40) =>
    request<{ entries: AuditEntry[] }>(`/v1/admin/audit?limit=${limit}`, { role: "admin" }),
};

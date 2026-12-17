import React from "react";
import { QueryClient } from "@tanstack/react-query";
import type { Forecast } from "./forecast";
import type { PackPlan } from "./Circularity";
import type { GovernanceVehicle } from "./Governance";
export type Reading = {
  id: string;
  date: string;
  value: number;
  miles: number;
  source: string;
  pack: string;
  state: string;
  actor: string;
  provenance: string;
  origin?: "service" | "intake";
  attachment?: string;
  method?: string;
  reference_basis?: string;
  exclusion_reason?: string;
  amendment_reason?: string;
};
export type LifeThreshold = {
  percent: number;
  label: string;
  state: "projected" | "at_or_below" | "no_measurable_loss" | "not_projectable";
  months_range: number[] | null;
  miles_range: number[] | null;
  beyond_horizon: boolean;
  open_ended?: boolean;
};
export type Life = {
  method: string;
  status: "projected" | "stable" | "insufficient_evidence";
  reason: string;
  annual_loss_pp: number | null;
  annual_loss_interval?: number[] | null;
  basis?: "bayesian_forecast";
  observed_trend?: { annual_loss_pp: number | null; reason: string | null };
  annual_miles: number | null;
  horizon_months: number;
  thresholds: LifeThreshold[];
  disclaimer: string;
};
export type Assessment = {
  as_of: string;
  input_ids: string[];
  exclusions?: { id: string; reason: string }[];
  method?: string;
  interval: number[] | null;
  quality: string;
  reason: string;
  warnings: string[];
  action: string;
  count: number;
  last: Reading | null;
  age_days?: number;
  slope: number | null;
  scenarios: { months: number; interval: number[] }[];
};
export type Vehicle = GovernanceVehicle & {
  id: string;
  year: number;
  make: string;
  model: string;
  stock: string;
  vin: string;
  miles: number;
  pack: string;
  scenario: string;
  base: number;
  included: string;
  revision: number;
  assessment: Assessment;
  life: Life;
  forecast?: Forecast;
  circularity?: PackPlan;
  readings: Reading[];
  evidence_state?: "none" | "baseline_only" | "history";
  baseline?: {
    reading_id: string;
    date: string;
    value: number;
    source: string;
    method?: string;
    reference_basis?: string;
  } | null;
  events: { id: string; date: string; type: string; notes: string }[];
  decisions: {
    id: string;
    accepted: number;
    at: string;
    newer_evidence: boolean;
    customer_note?: string;
  }[];
  activity: { id: string; action: string; actor: string; at: string }[];
  recommendation: {
    interval: number[] | null;
    reason: string;
    adjustment: number[] | null;
    uncapped?: number[] | null;
    reserve: number;
    pricing?: {
      horizon_years: number;
      health_at_horizon: number[];
      coverage?: number;
      typical_at_horizon: number;
      per_point: number;
      per_point_basis: string;
      source: { label: string; url: string | null };
      rate?: "market" | "pack_cost" | "flat" | "model_p";
      replacement?: {
        below: number;
        chance: number;
        typical_chance: number;
        pack_cost: number;
        warranty_months: number;
        amount: number;
      } | null;
      price_model?: { applied: "model_p" | "rule"; reason: string };
    } | null;
  };
};
export type Report = {
  newer_evidence?: boolean;
  id: string;
  vehicle: string;
  token: string;
  status: string;
  payload: Payload;
};
export type Payload = {
  vehicle: string;
  vin: string;
  version: number;
  interval: number[] | null;
  quality: string;
  reason: string;
  last: { date: string; value: number } | null;
  readings: Reading[];
  pack: string;
  life?: Life;
  warranty: string;
  dealer: string;
  as_of: string;
  generated_at: string;
  evidence_basis?: {
    state: "none" | "baseline_only" | "history";
    intake_readings: number;
    service_readings: number;
  };
  pack_context?: { start_date?: string; verification?: string };
  expires_on?: string;
  limitations: string;
};
export const qc = new QueryClient();
export const API_BASE = import.meta.env.VITE_API_URL || "";

// A cold serverless start can answer 502/503/504 once. GETs are safe to repeat; POSTs
// are not retried here (capture and decisions carry their own idempotency keys).
const RETRY_STATUS = [502, 503, 504];
export const RETRY_DELAY_MS = 800;

export async function api<T = any>(path: string, body?: unknown): Promise<T> {
  let r = await send(path, body);
  if (body === undefined && RETRY_STATUS.includes(r.status)) {
    await new Promise((done) => setTimeout(done, RETRY_DELAY_MS));
    r = await send(path, body);
  }
  return read<T>(r, path);
}

function send(path: string, body?: unknown) {
  return fetch(API_BASE + "/api" + path, {
    credentials: "include",
    method: body === undefined ? "GET" : "POST",
    headers:
      body instanceof FormData ? {} : { "Content-Type": "application/json" },
    body:
      body === undefined
        ? undefined
        : body instanceof FormData
          ? body
          : JSON.stringify(body),
  });
}

async function read<T>(r: Response, path: string): Promise<T> {
  if (!r.ok) {
    if (
      r.status === 401 &&
      path !== "/session" &&
      !path.startsWith("/public/")
    ) {
      window.dispatchEvent(new Event("battery-session-expired"));
    }
    const e = await r.json().catch(() => ({}));
    // Structured app errors carry a message; framework errors (404, 405) a plain string.
    const message =
      e.detail?.message ||
      (typeof e.detail === "string" ? e.detail : "") ||
      (r.status === 422
        ? "Please check the entered values and retry."
        : r.status >= 500
          ? "The server could not complete this request. Try again shortly."
          : "");
    throw Error(
      message ? `${message} (${r.status})` : `Request failed (${r.status})`,
    );
  }
  return r.json();
}
export const percent = (share: number) =>
  share > 0 && share < 0.01
    ? "under 1%"
    : share < 1 && share > 0.99
      ? "over 99%"
      : `${Math.round(share * 100)}%`;
/** A money range, or one figure when the cap makes both ends equal. */
export const moneyRange = (xs: number[], between = " to ") =>
  [...new Set(xs.map(money))].join(between);
export const money = (n: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(n);
export const date = (d: string) =>
  new Date(d.length === 10 ? d + "T12:00:00Z" : d).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    timeZone: "America/Chicago",
  });
export const interval = (n: number[] | null) =>
  n ? `${n[0]}–${n[1]}%` : "Not enough evidence";
export const monthsLabel = (m: number) =>
  m >= 120 ? `${Math.round(m / 12)} yrs` : `${(m / 12).toFixed(1)} yrs`;
export function Badge({
  children,
  tone = "neutral",
}: {
  children: React.ReactNode;
  tone?: string;
}) {
  return <span className={"badge " + tone}>{children}</span>;
}
/** "Error: This report has expired. (410)" -> "This report has expired." */
export function friendlyError(error: unknown) {
  const text = String(error)
    .replace(/^Error:\s*/, "")
    .replace(/\s*\(\d{3}\)$/, "");
  return /failed to fetch|networkerror|load failed/i.test(text)
    ? "We could not reach VoltVault. Check the connection and try again."
    : text || "This report is not available.";
}

export function ErrorBox({ error }: { error: string }) {
  return error ? (
    <div role="alert" className="error">
      {error}
    </div>
  ) : null;
}
export function Loading() {
  return (
    <div className="card loading" role="status" aria-label="Loading records">
      {[1, 2, 3, 4].map((i) => (
        <div key={i} />
      ))}
    </div>
  );
}

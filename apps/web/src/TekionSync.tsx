import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { PageBanner } from "./PageBanner";
import { TekionLoop } from "./TechBoard";
import { Badge, date, money } from "./core";

type Api = <T = any>(path: string, body?: unknown) => Promise<T>;
type Mode = "sandbox" | "shadow" | "write_back" | "pilot";

type Status = {
  connected: boolean;
  dealer: string;
  name?: string;
  mode?: Mode;
  modes?: Mode[];
  enabled?: boolean;
  timezone?: string;
  write_back?: string;
  event_delay_seconds?: number;
  events?: Record<string, number>;
  unmapped?: {
    id: string;
    event_type: string | null;
    record_ref: string | null;
    reason: string;
    created_at: string;
  }[];
  unmapped_count?: number;
  outbox?: {
    waiting: number;
    failed: number;
    held: number;
    shadow: number;
    sent: number;
    oldest_waiting_seconds: number | null;
  };
  outbox_items?: {
    id: string;
    stock: string;
    created_at: string;
    state?: string;
    attempts?: number;
    next_attempt_at?: string | null;
    reason?: string | null;
  }[];
  last_successful_sync?: string | null;
  model_versions?: Record<string, string>;
  alerts?: { id: string; kind: string; message: string; emailed: number }[];
  consent?: Record<string, { signed_date: string }>;
  candidates?: {
    id: string;
    vehicle: string;
    value: number;
    date: string;
    notes: string;
  }[];
  shadow?: {
    summary: {
      vehicles: number;
      with_offer: number;
      with_sale: number;
      compared: number;
      mean_sale_minus_ours: number | null;
      mean_sale_minus_dealer: number | null;
    };
    synthetic: boolean;
    label: string | null;
    evaluated: boolean;
  };
  apc: { configured: boolean; sandbox?: boolean };
};

const MODE_LABEL: Record<Mode, string> = {
  sandbox: "Sandbox",
  shadow: "Shadow",
  write_back: "Write-back",
  pilot: "Pilot",
};
const STATE_LABEL: Record<string, string> = {
  waiting: "Waiting to sync",
  failed: "Stopped retrying",
  held: "In outbox",
  shadow: "Not posted (shadow)",
  sent: "Sent",
};

const ago = (seconds: number | null | undefined) =>
  seconds == null
    ? "None waiting"
    : seconds < 60
      ? `${seconds} s`
      : `${Math.round(seconds / 60)} min`;

const signed = (n: number | null | undefined) =>
  n == null ? "Not yet evaluated" : (n >= 0 ? "+" : "−") + money(Math.abs(n));

/** Tekion sync (manager): per-dealer pipeline health, rollout mode and shadow results. */
export function TekionSync({ api }: { api: Api }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["apc-status"],
    queryFn: () => api<Status>("/integrations/apc/status"),
    refetchInterval: 30000,
  });
  const [message, setMessage] = useState("");
  const act = useMutation({
    mutationFn: ({ path, body }: { path: string; body: unknown }) =>
      api<Status>(path, body),
    onSuccess: (r, v) => {
      qc.setQueryData(["apc-status"], r);
      qc.invalidateQueries({ queryKey: ["tekion"] });
      if (v.path.endsWith("/process"))
        setMessage(
          `Processed ${(r as any).processed?.processed ?? 0} events. Outbox retried.`,
        );
      else setMessage("Saved.");
    },
    onError: (e) => setMessage(String((e as Error).message || e)),
  });
  const confirm = useMutation({
    mutationFn: (id: string) => api(`/capture-drafts/${id}/confirm`, {}),
    onSuccess: () => {
      setMessage("Reading confirmed and added to the assessment.");
      qc.invalidateQueries();
    },
    onError: (e) => setMessage(String((e as Error).message || e)),
  });
  const d = q.data;
  const run = (path: string, body: unknown = {}) =>
    act.mutate({ path: "/integrations/apc/" + path, body });

  return (
    <div className="page">
      <PageBanner label="Integrations" title="Tekion sync">
        Events in, appraisals out, and the checks between them.
      </PageBanner>
      {q.isError && <p role="alert">{String((q.error as Error).message)}</p>}
      {!d ? (
        !q.isError && <p aria-busy="true">Loading…</p>
      ) : !d.connected ? (
        <section className="card" aria-labelledby="apc-connect-title">
          <h2 id="apc-connect-title">Not connected</h2>
          <p>
            Real Tekion access needs partner approval. Until then, try the
            pipeline on our own sandbox with synthetic data.
          </p>
          <div className="tb-light">
            <TekionLoop />
          </div>
          <button
            className="btn primary"
            disabled={act.isPending}
            onClick={() => run("connect", { mode: "sandbox" })}
          >
            Connect to the sandbox
          </button>
        </section>
      ) : (
        <div className="settings-grid" data-testid="tekion-sync">
          <section className="card" aria-labelledby="apc-dealer-title">
            <h2 id="apc-dealer-title">{d.name}</h2>
            <p className="badge-row">
              <Badge tone={d.enabled ? "green" : "red"}>
                {d.enabled ? "On" : "Off"}
              </Badge>
              <Badge tone={d.mode === "shadow" ? "amber" : "teal"}>
                {MODE_LABEL[d.mode!]}
              </Badge>
              {d.apc.sandbox && <Badge tone="amber">Synthetic sandbox</Badge>}
            </p>
            <p className="muted">{d.write_back}</p>
            <label>
              Rollout mode{" "}
              <select
                value={d.mode}
                disabled={act.isPending}
                onChange={(e) => run("mode", { mode: e.target.value })}
              >
                {d.modes!.map((m) => (
                  <option key={m} value={m}>
                    {MODE_LABEL[m]}
                  </option>
                ))}
              </select>
            </label>
            <div className="tekion-actions">
              <button
                className="btn primary"
                disabled={act.isPending || !d.enabled}
                onClick={() => run("process")}
              >
                {act.isPending ? "Working…" : "Process now"}
              </button>
              <button
                className="btn secondary"
                disabled={act.isPending}
                onClick={() => run("enabled", { enabled: !d.enabled })}
              >
                {d.enabled ? "Turn off for this dealer" : "Turn back on"}
              </button>
            </div>
            <p className="muted small" aria-live="polite">
              {message}
            </p>
          </section>

          <section className="card" aria-labelledby="apc-health-title">
            <h2 id="apc-health-title">Sync health</h2>
            <div className="backtest-figures">
              <div>
                <strong data-testid="event-delay">
                  {d.event_delay_seconds ? ago(d.event_delay_seconds) : "0 s"}
                </strong>
                <small>event delay (target under 5 min)</small>
              </div>
              <div>
                <strong>
                  {(d.outbox?.waiting ?? 0) + (d.outbox?.failed ?? 0)}
                </strong>
                <small>
                  appraisals waiting to sync (oldest{" "}
                  {ago(d.outbox?.oldest_waiting_seconds)})
                </small>
              </div>
              <div>
                <strong>{d.unmapped_count}</strong>
                <small>unmapped records</small>
              </div>
            </div>
            <p className="small">
              Last successful sync:{" "}
              {d.last_successful_sync
                ? new Date(d.last_successful_sync).toLocaleString()
                : "None yet"}
            </p>
            <p className="small muted">
              Events: {d.events?.done ?? 0} applied, {d.events?.stale ?? 0}{" "}
              older than what we have, {d.events?.pending ?? 0} pending,{" "}
              {d.events?.error ?? 0} unmapped.
            </p>
            <p className="small muted">
              Models in use:{" "}
              {Object.entries(d.model_versions ?? {})
                .map(([k, v]) => `${k} ${v}`)
                .join(", ")}
            </p>
            {d.alerts?.length ? (
              <ul className="alert-list" aria-label="Alerts">
                {d.alerts.map((a) => (
                  <li key={a.id} role="status">
                    <Badge tone="red">Alert</Badge> {a.message}
                    {a.emailed ? " (emailed)" : ""}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="small">No alerts.</p>
            )}
          </section>

          <section className="card" aria-labelledby="apc-outbox-title">
            <h2 id="apc-outbox-title">Write-back outbox</h2>
            {d.outbox_items?.length ? (
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Stock</th>
                    <th>Status</th>
                    <th>Tries</th>
                    <th>Queued</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {d.outbox_items.map((o) => (
                    <tr key={o.id}>
                      <td>{o.stock}</td>
                      <td title={o.reason ?? ""}>
                        {STATE_LABEL[o.state ?? "held"] ?? o.state}
                      </td>
                      <td>{o.attempts ?? 0}</td>
                      <td>{date(o.created_at)}</td>
                      <td>
                        {o.state === "failed" && (
                          <button
                            className="btn-minimal"
                            onClick={() => run(`outbox/${o.id}/retry`)}
                          >
                            Retry
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted">No appraisals sent yet.</p>
            )}
          </section>

          <section className="card" aria-labelledby="apc-unmapped-title">
            <h2 id="apc-unmapped-title">Unmapped records</h2>
            <p className="muted small">
              Records we could not map. They are never guessed.
            </p>
            {d.unmapped?.length ? (
              <ul className="dataset-list">
                {d.unmapped.map((u) => (
                  <li key={u.id}>
                    <span>{u.reason}</span>
                    <small>
                      {u.event_type ?? "event"}
                      {u.record_ref ? `, ${u.record_ref}` : ""}
                    </small>
                  </li>
                ))}
              </ul>
            ) : (
              <p>None.</p>
            )}
          </section>

          <section className="card" aria-labelledby="apc-candidates-title">
            <h2 id="apc-candidates-title">Readings found in repair orders</h2>
            <p className="muted small">
              Read from technician notes. Each one needs a person to confirm it
              before it counts.
            </p>
            {d.candidates?.length ? (
              <ul className="dataset-list">
                {d.candidates.map((c) => (
                  <li key={c.id}>
                    <span>
                      {c.value}% on {date(c.date)} ({c.vehicle})
                    </span>
                    <small>{c.notes}</small>
                    <button
                      className="btn secondary"
                      disabled={confirm.isPending}
                      onClick={() => confirm.mutate(c.id)}
                    >
                      Confirm reading
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p>None waiting.</p>
            )}
          </section>

          <section className="card" aria-labelledby="apc-shadow-title">
            <h2 id="apc-shadow-title">Shadow comparison</h2>
            {d.shadow?.label && <Badge tone="amber">{d.shadow.label}</Badge>}
            <p className="muted small">
              Our offer, the dealer's own appraisal and the later sale price for
              the same cars.
            </p>
            <div className="backtest-figures">
              <div>
                <strong>{d.shadow?.summary.vehicles ?? 0}</strong>
                <small>
                  cars compared ({d.shadow?.summary.with_sale ?? 0} sold since)
                </small>
              </div>
              <div>
                <strong>
                  {signed(d.shadow?.summary.mean_sale_minus_ours)}
                </strong>
                <small>average sale price minus our offer</small>
              </div>
              <div>
                <strong>
                  {signed(d.shadow?.summary.mean_sale_minus_dealer)}
                </strong>
                <small>average sale price minus the dealer's appraisal</small>
              </div>
            </div>
            <a
              className="btn secondary"
              href="/api/integrations/apc/shadow-report?download=1"
            >
              Download JSON
            </a>
          </section>

          <section className="card" aria-labelledby="apc-consent-title">
            <h2 id="apc-consent-title">Data use</h2>
            {(["own_use", "pooled_training"] as const).map((scope) => (
              <label key={scope} className="consent-row">
                <input
                  type="checkbox"
                  checked={!!d.consent?.[scope]}
                  disabled={act.isPending}
                  onChange={(e) =>
                    run("consent", { scope, granted: e.target.checked })
                  }
                />{" "}
                {scope === "own_use"
                  ? "Use our data for our own pricing calibration"
                  : "Include our data in pooled model training"}
              </label>
            ))}
          </section>
        </div>
      )}
    </div>
  );
}

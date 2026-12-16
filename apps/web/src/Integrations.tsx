import { useState } from "react";
import { How } from "./explain";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

type Api = <T = any>(path: string, body?: unknown) => Promise<T>;
type Row = Record<string, string>;

/** Minimal CSV reader: quoted fields, escaped quotes, CRLF. First line is the header. */
export function parseCsv(text: string): Row[] {
  const lines: string[][] = [];
  let field = "",
    row: string[] = [],
    quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') ((field += '"'), i++);
      else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") (row.push(field), (field = ""));
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      (row.push(field), lines.push(row), (row = []), (field = ""));
    } else field += c;
  }
  if (field || row.length) (row.push(field), lines.push(row));
  const [head, ...body] = lines.filter((l) => l.some((v) => v.trim()));
  if (!head) return [];
  return body.map((l) =>
    Object.fromEntries(head.map((h, i) => [h.trim(), (l[i] ?? "").trim()])),
  );
}

type Score = { coverage: number; mean_abs_error: number; mean_width: number };
type Validation = {
  cars: number;
  health_model: {
    chosen: string;
    selection_reason: string;
    split: { train: number; calibration: number; test: number };
    no_reading: {
      model: Score;
      fleet_prior: Score;
      gradient_boosting: Score;
      age_bins: Score;
    };
    with_reading: { model: Score; previous: Score };
    by_age_group: {
      model: { from_years: number; cars: number; coverage: number }[];
    };
    per_year: number;
    per_10k_miles: number;
    reading_bias: number;
    reading_noise: number;
  };
  source: { label: string; url: string; licence: string };
  note: string;
};

const pct = (x: number) => `${Math.round(x * 100)}%`;

/** The battery health model, trained on real used EVs and scored on cars it never saw. */
export function RealWorldCheck({ api }: { api: Api }) {
  const q = useQuery({
    queryKey: ["real-world"],
    queryFn: () => api<Validation>("/validation/real-world"),
    staleTime: Infinity,
  });
  if (q.isError) return null;
  const d = q.data;
  if (!d)
    return (
      <section className="card backtest-card" aria-busy="true">
        Loading health model results…
      </section>
    );
  const m = d.health_model;
  const rows: [string, Score, boolean][] = [
    ["Fleet average (previous)", m.no_reading.fleet_prior, false],
    ["Age-group percentiles", m.no_reading.age_bins, false],
    [
      "Gradient boosting",
      m.no_reading.gradient_boosting,
      m.chosen === "gradient_boosting",
    ],
    ["Linear model", m.no_reading.model, m.chosen === "linear"],
  ];
  return (
    <section className="card backtest-card" aria-labelledby="realworld-title">
      <div className="how-title">
        <h2 id="realworld-title">Battery health model, tested on real EVs</h2>
        <How k="model_health" />
      </div>
      <div className="backtest-figures">
        <div>
          <strong>{m.no_reading.model.mean_abs_error} pts</strong>
          <small>
            average error from age and mileage alone (fleet average:{" "}
            {m.no_reading.fleet_prior.mean_abs_error})
          </small>
        </div>
        <div>
          <strong>{m.with_reading.model.mean_abs_error} pts</strong>
          <small>
            with the car's own reading (previous:{" "}
            {m.with_reading.previous.mean_abs_error})
          </small>
        </div>
        <div>
          <strong>{m.split.test}</strong>
          <small>
            held-out cars from Czechia, Slovakia and Poland, of{" "}
            {d.cars.toLocaleString()}
          </small>
        </div>
      </div>
      <table className="rw-curve rw-models">
        <caption>Without a reading, scored on the test cars</caption>
        <thead>
          <tr>
            <th scope="col">Model</th>
            <th scope="col">Error</th>
            <th scope="col">80% range width</th>
            <th scope="col">Inside range</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, r, shipped]) => (
            <tr key={name} className={shipped ? "is-shipped" : undefined}>
              <th scope="row">
                {name}
                {shipped && <span className="badge green">In use</span>}
              </th>
              <td>{r.mean_abs_error} pts</td>
              <td>{r.mean_width} pts</td>
              <td>{pct(r.coverage)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <details>
        <summary>Why this model, and what it learned</summary>
        <p className="muted small">
          {m.selection_reason}. The 80% range is calibrated per age group:{" "}
          {m.by_age_group.model
            .map((g) => `${pct(g.coverage)} at ${g.from_years}+ yrs`)
            .join(", ")}
          .
        </p>
        <p className="muted small">
          Learned from the data: {Math.abs(m.per_year)} points a year plus{" "}
          {Math.abs(m.per_10k_miles)} per 10,000 miles. Car dashboards read{" "}
          {Math.abs(m.reading_bias)} points low on average with ±
          {m.reading_noise} noise, so their readings are corrected and weighted
          accordingly. {d.note}
        </p>
        <p className="muted small">
          Data:{" "}
          <a href={d.source.url} target="_blank" rel="noreferrer">
            {d.source.label}
          </a>
        </p>
      </details>
    </section>
  );
}

type Calibration = {
  status: "none" | "insufficient" | "inconclusive" | "calibrated";
  sales?: number;
  skipped?: number;
  min_sales: number;
  min_per_model?: number;
  per_point?: number;
  interval?: [number, number];
  r2?: number;
  models?: string[];
  reason?: string;
  filename?: string | null;
};
type Status = {
  mode: "exports" | "apc";
  apc: { configured: boolean; missing: string[]; note: string };
  imported_vehicles: number;
  last_import: {
    created: number;
    updated: number;
    skipped: number;
    problems: { row: number; reason: string }[];
    filename: string | null;
    at: string;
  } | null;
  calibration: Calibration;
  model_p?: {
    progress: {
      label: string;
      measured_trade_ins: number;
      min_pooled: number;
      min_per_model: number;
      trade_ins: number;
      synthetic_trade_ins: number;
      models_with_own_effect: string[];
    };
    applied: { applied: "model_p" | "rule"; reason: string };
    last_report: {
      as_of: string;
      status: string;
      reason: string | null;
      version: string;
    } | null;
  };
  outbox: {
    id: string;
    vehicle: string;
    stock: string;
    created_at: string;
    delivered: boolean;
    channel: string;
    reason?: string;
    state?: string;
  }[];
  outbox_count: number;
};

function CsvButton({
  label,
  onRows,
  busy,
}: {
  label: string;
  onRows: (rows: Row[], name: string) => void;
  busy: boolean;
}) {
  return (
    <label className={"btn secondary csv-button" + (busy ? " is-busy" : "")}>
      {busy ? "Importing…" : label}
      <input
        type="file"
        accept=".csv,text/csv"
        disabled={busy}
        onChange={async (e) => {
          const f = e.target.files?.[0];
          e.target.value = "";
          if (f) onRows(parseCsv(await f.text()), f.name);
        }}
      />
    </label>
  );
}

/** Tekion DMS connection: exports in, appraisals out, market calibration of the battery price. */
export function TekionConnector({ api }: { api: Api }) {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["tekion"],
    queryFn: () => api<Status>("/integrations/tekion"),
  });
  const [message, setMessage] = useState("");
  const done = (text: string) => {
    setMessage(text);
    qc.invalidateQueries();
  };
  const fail = (e: unknown) => setMessage(String((e as Error).message || e));
  const inventory = useMutation({
    mutationFn: (b: { rows: Row[]; filename: string }) =>
      api<any>("/integrations/tekion/inventory", b),
    onSuccess: (r) =>
      done(
        `Inventory imported: ${r.created} new, ${r.updated} updated, ${r.skipped} skipped.`,
      ),
    onError: fail,
  });
  const deals = useMutation({
    mutationFn: (b: { rows: Row[]; filename: string }) =>
      api<Calibration>("/integrations/tekion/deals", b),
    onSuccess: (r) =>
      done(
        r.status === "calibrated"
          ? `Market rate set from ${r.sales} sales.`
          : r.reason || "Not enough evidence.",
      ),
    onError: fail,
  });
  const clear = useMutation({
    mutationFn: () => api("/pricing/calibration/clear", {}),
    onSuccess: () => done("Policy rate restored."),
    onError: fail,
  });
  const d = q.data;
  if (q.isError) return null;
  const c = d?.calibration;
  return (
    <section className="card tekion-card" aria-labelledby="tekion-title">
      <h2 id="tekion-title">Tekion DMS connection</h2>
      {!d ? (
        <p aria-busy="true">Loading…</p>
      ) : (
        <>
          <p>
            <span className={"badge " + (d.mode === "apc" ? "green" : "amber")}>
              {d.mode === "apc"
                ? "Live: Tekion APC"
                : "Connected by DMS export"}
            </span>
          </p>
          <p className="muted">
            {d.mode === "apc"
              ? "Appraisals post to Tekion APC and are kept in the outbox."
              : "Import Tekion reports as CSV. Appraisals queue in the outbox until Tekion APC partner credentials are set."}
          </p>

          <h3>Bring data in</h3>
          <div className="tekion-actions">
            <CsvButton
              label="Import inventory CSV"
              busy={inventory.isPending}
              onRows={(rows, filename) => inventory.mutate({ rows, filename })}
            />
            <CsvButton
              label="Import closed EV deals CSV"
              busy={deals.isPending}
              onRows={(rows, filename) => deals.mutate({ rows, filename })}
            />
          </div>
          <p className="muted small">
            Synthetic samples to try:{" "}
            <a href="/samples/tekion-inventory-sample.csv" download>
              inventory
            </a>
            ,{" "}
            <a href="/samples/tekion-closed-deals-sample.csv" download>
              closed deals
            </a>
            . {d.imported_vehicles} vehicle
            {d.imported_vehicles === 1 ? "" : "s"} imported from Tekion so far.
          </p>
          {message && (
            <p className="tekion-message" aria-live="polite">
              {message}
            </p>
          )}
          {d.last_import?.problems.length ? (
            <details>
              <summary>
                {d.last_import.skipped} rows skipped in the last import
              </summary>
              <ul>
                {d.last_import.problems.map((p) => (
                  <li key={p.row}>
                    Row {p.row}: {p.reason}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}

          <div className="how-title">
            <h3>Market value of battery health</h3>
            <How
              k="value_per_point"
              note={`${(c?.sales ?? 0).toLocaleString()} of ${(c?.min_sales ?? 300).toLocaleString()} measured sales so far`}
            />
          </div>
          <p className="muted small" data-testid="calibration-progress">
            {(c?.sales ?? 0).toLocaleString()} of{" "}
            {(c?.min_sales ?? 300).toLocaleString()} measured sales
          </p>
          {c?.status === "calibrated" ? (
            <>
              <div className="backtest-figures tekion-figures">
                <div>
                  <strong>${c.per_point?.toLocaleString()}</strong>
                  <small>
                    per health point, from {c.sales} of your EV sales
                  </small>
                </div>
                <div>
                  <strong>
                    ${c.interval?.[0].toLocaleString()}–$
                    {c.interval?.[1].toLocaleString()}
                  </strong>
                  <small>80% range</small>
                </div>
              </div>
              <p className="muted small">
                Price fitted on age, mileage, model and battery health (R²{" "}
                {c.r2}). Appraisals now use this rate.{" "}
                <button
                  className="link-button"
                  onClick={() => clear.mutate()}
                  disabled={clear.isPending}
                >
                  Use policy rate instead
                </button>
              </p>
            </>
          ) : (
            <p className="muted">
              {c?.status === "none"
                ? `Appraisals use the policy rate (pack replacement cost per kWh). Import at least ${c.min_sales} closed EV deals with a measured battery health to price health from your own sales.`
                : `${c?.reason}. Appraisals keep the policy rate.`}
            </p>
          )}

          {d.model_p && (
            <section data-testid="model-p-card">
              <h3>Model P: trade-in value</h3>
              <p className="muted small" data-testid="model-p-progress">
                {d.model_p.progress.label}
                {d.model_p.progress.synthetic_trade_ins
                  ? ` (${d.model_p.progress.synthetic_trade_ins} synthetic sandbox trade-ins are not counted)`
                  : ""}
              </p>
              <p className="muted small">
                {d.model_p.applied.applied === "model_p"
                  ? "Appraisals price battery health with Model P."
                  : `Appraisals use the pricing rule until Model P has ${d.model_p.progress.min_pooled} measured trade-ins (${d.model_p.progress.min_per_model} per model for a model's own effect) and passes its ship rules.`}
              </p>
              <p className="muted small" data-testid="model-p-report">
                {d.model_p.last_report
                  ? `Last run ${d.model_p.last_report.as_of}: ${d.model_p.last_report.reason ?? d.model_p.last_report.status}.`
                  : "No training run yet."}
              </p>
            </section>
          )}

          <h3>Appraisals sent</h3>
          {d.outbox.length ? (
            <ul className="tekion-outbox">
              {d.outbox.map((o) => (
                <li key={o.id}>
                  <span>{o.stock}</span>
                  <span
                    className={
                      "badge " +
                      (o.delivered
                        ? "green"
                        : o.state === "failed"
                          ? "red"
                          : "amber")
                    }
                  >
                    {o.delivered
                      ? "Delivered"
                      : o.state === "waiting"
                        ? "Waiting to sync"
                        : o.state === "failed"
                          ? "Stopped retrying"
                          : o.state === "shadow"
                            ? "Not posted (shadow)"
                            : "In outbox"}
                  </span>
                  <small>{new Date(o.created_at).toLocaleString()}</small>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">
              None yet. Use “Send to Tekion” on a vehicle's appraisal.
            </p>
          )}
          {!d.apc.configured && <p className="muted small">{d.apc.note}</p>}
        </>
      )}
    </section>
  );
}

/** Appraisal desk action: hand the battery appraisal to the DMS deal. */
export function SendToTekion({
  id,
  ready,
  api,
}: {
  id: string;
  ready: boolean;
  api: Api;
}) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () =>
      api<{ delivered: boolean; state?: string }>(
        `/vehicles/${id}/tekion/push`,
        {},
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tekion"] }),
  });
  return (
    <div className="tekion-send">
      <button
        className="btn secondary"
        onClick={() => m.mutate()}
        disabled={!ready || m.isPending}
      >
        {m.isPending ? "Sending…" : "Send to Tekion"}
      </button>
      <small aria-live="polite">
        {!ready
          ? "Needs a battery reading first."
          : m.isError
            ? (m.error as Error).message
            : m.data
              ? m.data.delivered
                ? "Delivered to Tekion."
                : m.data.state === "waiting"
                  ? "Waiting to sync with Tekion."
                  : m.data.state === "shadow"
                    ? "Shadow mode: not posted."
                    : "Queued in the Tekion outbox."
              : ""}
      </small>
    </div>
  );
}

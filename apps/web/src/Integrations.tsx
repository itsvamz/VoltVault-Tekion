import { useState } from "react";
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
      if (c === '"' && text[i + 1] === '"') (field += '"'), i++;
      else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") row.push(field), (field = "");
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(field), lines.push(row), (row = []), (field = "");
    } else field += c;
  }
  if (field || row.length) row.push(field), lines.push(row);
  const [head, ...body] = lines.filter((l) => l.some((v) => v.trim()));
  if (!head) return [];
  return body.map((l) => Object.fromEntries(head.map((h, i) => [h.trim(), (l[i] ?? "").trim()])));
}

type Validation = {
  cars: number;
  median_age_years: number;
  dashboard_to_independent: { coverage: number; target: number; mean_abs_error: number };
  prior_only: { coverage: number };
  ageing: { loss_per_year: number; ci95: [number, number]; prior_loss_per_year: number };
  bms_gap: { mean: number; within_3_points: number; p10: number; p90: number };
  curve: { years: [number, number]; cars: number; median: number; p10: number; p90: number; prior: number }[];
  source: { label: string; url: string; licence: string };
  note: string;
};

/** The forecast checked against 2,742 real used EVs it was never fitted on. */
export function RealWorldCheck({ api }: { api: Api }) {
  const q = useQuery({ queryKey: ["real-world"], queryFn: () => api<Validation>("/validation/real-world"), staleTime: Infinity });
  if (q.isError) return null;
  const d = q.data;
  if (!d) return <section className="card backtest-card" aria-busy="true">Loading real-world check…</section>;
  return (
    <section className="card backtest-card" aria-labelledby="realworld-title">
      <h2 id="realworld-title">Checked on real used EVs</h2>
      <div className="backtest-figures">
        <div>
          <strong>{Math.round(d.dashboard_to_independent.coverage * 100)}%</strong>
          <small>
            of independent battery tests fell inside the 80% range set from the car's own reading (target{" "}
            {Math.round(d.dashboard_to_independent.target * 100)}%)
          </small>
        </div>
        <div>
          <strong>{d.dashboard_to_independent.mean_abs_error} pts</strong>
          <small>average error against the independent test</small>
        </div>
        <div>
          <strong>{d.cars.toLocaleString()}</strong>
          <small>used EVs, median {d.median_age_years} years old</small>
        </div>
      </div>
      <table className="rw-curve">
        <caption>Measured health by age vs the fleet prior</caption>
        <thead>
          <tr>
            <th scope="col">Age</th>
            <th scope="col">Cars</th>
            <th scope="col">Middle 80% measured</th>
            <th scope="col">Median</th>
            <th scope="col">Prior</th>
          </tr>
        </thead>
        <tbody>
          {d.curve.map((c) => (
            <tr key={c.years[0]}>
              <th scope="row">
                {c.years[0]}–{c.years[1]} yrs
              </th>
              <td>{c.cars}</td>
              <td>
                <span className="rw-band" role="img" aria-label={`${c.p10} to ${c.p90}%`}>
                  <i style={{ left: `${(c.p10 - 70) * (100 / 35)}%`, width: `${(c.p90 - c.p10) * (100 / 35)}%` }} />
                  <b style={{ left: `${(c.prior - 70) * (100 / 35)}%` }} />
                </span>
              </td>
              <td>{c.median}%</td>
              <td>{c.prior}%</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">
        These cars lose {d.ageing.loss_per_year} points a year (95% range {d.ageing.ci95.join("–")}), slower than the
        prior's {d.ageing.prior_loss_per_year}, so the prior is on the cautious side. Car-reported health was within 3
        points of the independent test for {Math.round(d.bms_gap.within_3_points * 100)}% of cars. {d.note}
      </p>
      <p className="muted">
        Data:{" "}
        <a href={d.source.url} target="_blank" rel="noreferrer">
          {d.source.label}
        </a>
      </p>
    </section>
  );
}

type Calibration = {
  status: "none" | "insufficient" | "inconclusive" | "calibrated";
  sales?: number;
  skipped?: number;
  min_sales: number;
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
  last_import: { created: number; updated: number; skipped: number; problems: { row: number; reason: string }[]; filename: string | null; at: string } | null;
  calibration: Calibration;
  outbox: { id: string; vehicle: string; stock: string; created_at: string; delivered: boolean; channel: string; reason?: string }[];
  outbox_count: number;
};

function CsvButton({ label, onRows, busy }: { label: string; onRows: (rows: Row[], name: string) => void; busy: boolean }) {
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
  const q = useQuery({ queryKey: ["tekion"], queryFn: () => api<Status>("/integrations/tekion") });
  const [message, setMessage] = useState("");
  const done = (text: string) => {
    setMessage(text);
    qc.invalidateQueries();
  };
  const fail = (e: unknown) => setMessage(String((e as Error).message || e));
  const inventory = useMutation({
    mutationFn: (b: { rows: Row[]; filename: string }) => api<any>("/integrations/tekion/inventory", b),
    onSuccess: (r) => done(`Inventory imported: ${r.created} new, ${r.updated} updated, ${r.skipped} skipped.`),
    onError: fail,
  });
  const deals = useMutation({
    mutationFn: (b: { rows: Row[]; filename: string }) => api<Calibration>("/integrations/tekion/deals", b),
    onSuccess: (r) => done(r.status === "calibrated" ? `Market rate set from ${r.sales} sales.` : r.reason || "Not enough evidence."),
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
              {d.mode === "apc" ? "Live: Tekion APC" : "Connected by DMS export"}
            </span>
          </p>
          <p className="muted">
            {d.mode === "apc"
              ? "Appraisals post to Tekion APC and are kept in the outbox."
              : "Import Tekion reports as CSV. Appraisals queue in the outbox until Tekion APC partner credentials are set."}
          </p>

          <h3>Bring data in</h3>
          <div className="tekion-actions">
            <CsvButton label="Import inventory CSV" busy={inventory.isPending} onRows={(rows, filename) => inventory.mutate({ rows, filename })} />
            <CsvButton label="Import closed EV deals CSV" busy={deals.isPending} onRows={(rows, filename) => deals.mutate({ rows, filename })} />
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
            . {d.imported_vehicles} vehicles imported from Tekion so far.
          </p>
          {message && (
            <p className="tekion-message" aria-live="polite">
              {message}
            </p>
          )}
          {d.last_import?.problems.length ? (
            <details>
              <summary>{d.last_import.skipped} rows skipped in the last import</summary>
              <ul>
                {d.last_import.problems.map((p) => (
                  <li key={p.row}>
                    Row {p.row}: {p.reason}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}

          <h3>Market value of battery health</h3>
          {c?.status === "calibrated" ? (
            <>
              <div className="backtest-figures tekion-figures">
                <div>
                  <strong>${c.per_point?.toLocaleString()}</strong>
                  <small>per health point, from {c.sales} of your EV sales</small>
                </div>
                <div>
                  <strong>
                    ${c.interval?.[0].toLocaleString()}–${c.interval?.[1].toLocaleString()}
                  </strong>
                  <small>80% range</small>
                </div>
              </div>
              <p className="muted small">
                Price fitted on age, mileage, model and battery health (R² {c.r2}). Appraisals now use this rate.{" "}
                <button className="link-button" onClick={() => clear.mutate()} disabled={clear.isPending}>
                  Use policy rate instead
                </button>
              </p>
            </>
          ) : (
            <p className="muted">
              {c?.status === "none"
                ? `Appraisals use the policy rate (pack cost per kWh). Import at least ${c.min_sales} closed EV deals with a recorded battery health to price health from your own sales.`
                : `${c?.reason}. Appraisals keep the policy rate.`}
            </p>
          )}

          <h3>Appraisals sent</h3>
          {d.outbox.length ? (
            <ul className="tekion-outbox">
              {d.outbox.map((o) => (
                <li key={o.id}>
                  <span>{o.stock}</span>
                  <span className={"badge " + (o.delivered ? "green" : "amber")}>{o.delivered ? "Delivered" : "In outbox"}</span>
                  <small>{new Date(o.created_at).toLocaleString()}</small>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">None yet. Use “Send to Tekion” on a vehicle's appraisal.</p>
          )}
          {!d.apc.configured && <p className="muted small">{d.apc.note}</p>}
        </>
      )}
    </section>
  );
}

/** Appraisal desk action: hand the battery appraisal to the DMS deal. */
export function SendToTekion({ id, ready, api }: { id: string; ready: boolean; api: Api }) {
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api<{ delivered: boolean }>(`/vehicles/${id}/tekion/push`, {}),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tekion"] }),
  });
  return (
    <div className="tekion-send">
      <button className="btn secondary" onClick={() => m.mutate()} disabled={!ready || m.isPending}>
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
                : "Queued in the Tekion outbox."
              : ""}
      </small>
    </div>
  );
}

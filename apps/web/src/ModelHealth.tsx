import { useQuery } from "@tanstack/react-query";
import { How } from "./explain";

type Api = <T = unknown>(path: string, body?: unknown) => Promise<T>;
export type PipelineTest = {
  readings: number;
  coverage: number | null;
  mean_abs_error: number | null;
  would_flag: string[];
  note: string;
};
export type Drift = {
  model: string;
  window: number;
  target: number;
  headline: string;
  readings: number;
  coverage: number | null;
  mean_abs_error: number | null;
  alerts: string[];
  status: "ok" | "alert" | "no_data";
  note: string;
  reference: { mean_abs_error: number; label: string };
  thresholds: { min_coverage: number; max_error: number };
  pipeline_test: PipelineTest | null;
  us_validation?: {
    tests: number;
    needed: number;
    label: string;
    locked: boolean;
    releases_opened: number;
    note: string;
  };
};

const pct = (x: number) => `${Math.round(x * 100)}%`;

/** Sources: Model H compared with real confirmed battery tests only (manager only). */
export function ModelHealth({ api }: { api: Api }) {
  const q = useQuery({
    queryKey: ["ml-drift"],
    queryFn: () => api<Drift>("/ml/drift"),
  });
  if (q.isError) return null;
  const d = q.data;
  if (!d)
    return (
      <section className="card backtest-card" aria-busy="true">
        Loading model health…
      </section>
    );
  const p = d.pipeline_test;
  return (
    <section
      className="card backtest-card"
      aria-labelledby="model-health-title"
      data-testid="model-health"
    >
      <div className="how-title">
        <h2 id="model-health-title">Model health</h2>
        <How k="model_drift" />
      </div>
      <p data-testid="model-health-headline">
        <strong>{d.headline}</strong>
      </p>
      <p className="muted small">
        Model H's estimate from age and mileage, compared with each real
        confirmed battery test (latest {d.window} count). The car's own BMS
        value is not a test.
      </p>
      {d.status !== "no_data" && (
        <div className="backtest-figures">
          <div>
            <strong>{pct(d.coverage ?? 0)}</strong>
            <small>
              inside the 80% range (alert below {pct(d.thresholds.min_coverage)}
              )
            </small>
          </div>
          <div>
            <strong>{d.mean_abs_error} pts</strong>
            <small>
              average error (alert above {d.thresholds.max_error}; reference{" "}
              {d.reference.mean_abs_error})
            </small>
          </div>
        </div>
      )}
      {d.alerts.map((a) => (
        <div className="warning" key={a}>
          Alert: {a}.
        </div>
      ))}
      <p className="muted small">{d.note}</p>
      <p className="muted small">Reference: {d.reference.label}.</p>
      {d.us_validation && (
        <p className="muted small" data-testid="us-validation">
          <strong>{d.us_validation.label}</strong>
          {d.us_validation.locked
            ? `. Locked set full; opened for ${d.us_validation.releases_opened} release${d.us_validation.releases_opened === 1 ? "" : "s"}.`
            : `. ${d.us_validation.note}`}
        </p>
      )}
      {p && (
        <details data-testid="model-health-pipeline">
          <summary>
            Pipeline test on demo data (synthetic, not model performance)
          </summary>
          <p className="muted small">
            {p.readings} synthetic reading{p.readings === 1 ? "" : "s"}
            {p.coverage !== null &&
              `: ${pct(p.coverage)} inside the 80% range, ${p.mean_abs_error} pts average error`}
            .
          </p>
          {p.would_flag.length > 0 && (
            <p className="muted small">
              The checks would flag: {p.would_flag.join("; ")}. This proves the
              alert path runs; it says nothing about the model.
            </p>
          )}
          <p className="muted small">{p.note}</p>
        </details>
      )}
    </section>
  );
}

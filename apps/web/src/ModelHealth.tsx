import { useQuery } from "@tanstack/react-query";
import { How } from "./explain";

type Api = <T = unknown>(path: string, body?: unknown) => Promise<T>;
export type Drift = {
  model: string;
  window: number;
  readings: number;
  coverage: number | null;
  mean_abs_error: number | null;
  alerts: string[];
  status: "ok" | "alert" | "no_data";
  synthetic: boolean;
  note: string;
  reference: { mean_abs_error: number; label: string };
  thresholds: { min_coverage: number; max_error: number };
};

const pct = (x: number) => `${Math.round(x * 100)}%`;

/** Sources: Model H compared with every confirmed diagnostic test (manager only). */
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
      {d.synthetic && <span className="badge amber">Synthetic demo data</span>}
      <p className="muted small">
        Model H's estimate from age and mileage, compared with every confirmed
        diagnostic or independent test: {d.readings} reading
        {d.readings === 1 ? "" : "s"} so far (latest {d.window} count).
      </p>
      {d.status === "no_data" ? (
        <p>No confirmed diagnostic tests yet.</p>
      ) : (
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
          {d.synthetic ? "Would alert on real data: " : "Alert: "}
          {a}.
        </div>
      ))}
      <p className="muted small">{d.note}</p>
      <p className="muted small">Reference: {d.reference.label}.</p>
    </section>
  );
}

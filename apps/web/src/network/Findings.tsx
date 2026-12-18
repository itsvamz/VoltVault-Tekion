import { useQuery } from "@tanstack/react-query";
import { api, Badge } from "../core";
import { Stat } from "./DataDrop";
import "./network.css";

type Found = {
  cars: number;
  without_reading: number;
  health: { from: number; to: number; cars: number }[];
  test_first: {
    car: string;
    vin_end: string;
    health: number;
    range: [number, number];
    readings: number;
    confidence_gain: number;
    route_change_chance: number;
  }[];
};
type Run = {
  run_id: string;
  filename: string;
  status: string;
  synthetic: boolean;
  report: { found?: Found | null };
};
const n = (x: number) => x.toLocaleString("en-US");

/** What the model found in the last file that was loaded. */
export function Findings() {
  const q = useQuery({
    queryKey: ["ingest-runs"],
    queryFn: () => api<{ items: Run[] }>("/battery-network/runs"),
    retry: false,
  });
  const run = q.data?.items.find((r) => r.status === "done" && r.report.found);
  const f = run?.report.found;
  if (!run || !f)
    return (
      <section className="card">
        <p>Import a file above to see its cars here.</p>
      </section>
    );
  const most = Math.max(...f.health.map((b) => b.cars));
  const label = (b: Found["health"][number]) =>
    b.from ? `${b.from}–${b.to}%` : `Under ${b.to}%`;
  return (
    <div data-testid="findings" className="net-found">
      <section className="card" aria-labelledby="found-title">
        <h3 id="found-title">
          Battery health today{" "}
          {run.synthetic && <Badge tone="amber">Synthetic data</Badge>}
        </h3>
        <p className="net-note">From: {run.filename}</p>
        <div className="net-stats">
          <Stat v={n(f.cars)} t="electric cars scored" />
          <Stat
            v={n(f.without_reading)}
            t="need a reading: they have none yet"
          />
        </div>
        <ul className="net-bars" aria-label="Cars by estimated battery health">
          {f.health.map((b) => (
            <li key={b.from}>
              <span>{label(b)}</span>
              <span className="net-bar" aria-hidden="true">
                <i style={{ width: `${(100 * b.cars) / most}%` }} />
              </span>
              <strong>
                {n(b.cars)} <span className="sr-only">cars</span>
              </strong>
            </li>
          ))}
        </ul>
        <p className="net-note">
          Cars by estimated health. A car with no reading is estimated from its
          age, miles and pack size.
        </p>
      </section>
      <section className="card" aria-labelledby="first-title">
        <h3 id="first-title">Test these first</h3>
        <p className="net-note">
          Ranked by how much one reading would firm up the car's next route, the
          same ranking as the dashboard.
        </p>
        <ol className="net-first">
          {f.test_first.map((c) => (
            <li key={c.vin_end}>
              <div>
                <strong>{c.car}</strong>
                <small>
                  VIN ending {c.vin_end}, {c.readings || "no"}{" "}
                  {c.readings === 1 ? "reading" : "readings"}
                </small>
              </div>
              <div className="num">
                <strong>
                  {Math.round(c.range[0])}–{Math.round(c.range[1])}%
                </strong>
                <small>
                  +{c.confidence_gain} pts confidence,{" "}
                  {Math.round(c.route_change_chance * 100)}% may reroute
                </small>
              </div>
            </li>
          ))}
        </ol>
      </section>
    </div>
  );
}

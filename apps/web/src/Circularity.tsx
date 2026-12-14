import { Link } from "react-router-dom";
import { How } from "./explain";
import { useQuery } from "@tanstack/react-query";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BrainCircuit, Crosshair, Leaf, Plus, Recycle } from "lucide-react";
import { PageBanner } from "./PageBanner";

/** "1 yr", "0.9 yrs", "13.3 yrs". */
const yrs = (n: number) => `${n} ${n === 1 ? "yr" : "yrs"}`;
type Api = <T = any>(path: string, body?: unknown) => Promise<T>;
type Route = "keep" | "disclose" | "second_life";

export type PackPlan = {
  id: string;
  stock?: string;
  year: number;
  make: string;
  model: string;
  route: Route | null;
  status: "confident" | "measure" | "borderline";
  label: string;
  likely?: string;
  reason: string;
  probabilities?: Record<Route, number>;
  confidence?: number;
  health_now?: number;
  health_at_horizon?: number;
  readings_used?: number;
  years_to_second_life?: number | null;
  value_of_reading: number;
  route_change_chance: number | null;
  capacity_kwh: number[] | null;
  kwh_in_use?: number[];
  embodied_t_co2e?: number[];
};

type Plan = {
  as_of: string;
  horizon_years: number;
  thresholds: { retail: number; second_life: number };
  counts: Record<Route | "measure_first" | "borderline", number>;
  packs: number;
  mwh_in_use: number[];
  embodied_t_co2e_in_use: number[];
  measure_next: string[];
  pipeline: {
    year: number;
    mwh: number;
    low: number;
    high: number;
    packs: number;
  }[];
  sources: { label: string; url: string }[];
  disclaimer: string;
  items: PackPlan[];
};

const ROUTE_COLOR: Record<Route, string> = {
  keep: "#0d9488",
  disclose: "#c58a1c",
  second_life: "#2563eb",
};
const ROUTE_NAME: Record<Route, string> = {
  keep: "Retail",
  disclose: "Retail + disclosure",
  second_life: "Second life",
};
const STATUS_TONE = {
  confident: "teal",
  measure: "amber",
  borderline: "neutral",
};

const range = (r: number[] | undefined | null, unit = "") =>
  !r ? "—" : r[0] === r[1] ? `${r[0]}${unit}` : `${r[0]}–${r[1]}${unit}`;

function ProbabilityBar({ p }: { p?: Record<Route, number> }) {
  if (!p) return <span className="muted">Unknown</span>;
  const label = (Object.keys(ROUTE_NAME) as Route[])
    .map((k) => `${ROUTE_NAME[k]} ${Math.round(p[k] * 100)}%`)
    .join(", ");
  return (
    <div className="circ-bar" role="img" aria-label={label} title={label}>
      {(Object.keys(ROUTE_NAME) as Route[]).map((k) =>
        p[k] > 0.005 ? (
          <span
            key={k}
            style={{ width: `${p[k] * 100}%`, background: ROUTE_COLOR[k] }}
          />
        ) : null,
      )}
    </div>
  );
}

/** Compact per-vehicle card for the vehicle screen. */
export function CircularityCard({ plan }: { plan?: PackPlan }) {
  if (!plan) return null;
  return (
    <section className="card circ-card" aria-labelledby="circ-card-title">
      <div className="circ-card-head">
        <Recycle size={18} />
        <h2 id="circ-card-title">Next life for this pack</h2>
        <span className={"badge " + STATUS_TONE[plan.status]}>
          {plan.label}
        </span>
        <How k="route" />
      </div>
      <ProbabilityBar p={plan.probabilities} />
      <p>{plan.reason}.</p>
      <div className="circ-card-facts">
        {plan.years_to_second_life != null && (
          <span>
            <small>70% second-life window</small>
            <strong>~{yrs(plan.years_to_second_life)}</strong>
          </span>
        )}
        {plan.embodied_t_co2e && (
          <span>
            <small>Embodied manufacturing CO₂e</small>
            <strong>{range(plan.embodied_t_co2e, " t")}</strong>
          </span>
        )}
        {plan.route_change_chance != null && plan.status === "measure" && (
          <span>
            <small>Chance one reading changes the route</small>
            <strong>{Math.round(plan.route_change_chance * 100)}%</strong>
          </span>
        )}
      </div>
      <Link className="circ-link" to="/circularity">
        Open the circularity planner
      </Link>
    </section>
  );
}

export function CircularityPage({ api }: { api: Api }) {
  const session = useQuery({
    queryKey: ["session"],
    queryFn: () => api("/session"),
    retry: false,
  });
  const q = useQuery({
    queryKey: ["circularity"],
    queryFn: () => api<Plan>("/circularity"),
  });
  const canCapture = session.data?.role && session.data.role !== "sales";
  if (q.isPending) return <div className="page">Running the planner…</div>;
  if (q.error || !q.data)
    return (
      <div className="page">
        <p role="alert">The planner could not load. {String(q.error ?? "")}</p>
      </div>
    );
  const d = q.data;
  const byId = Object.fromEntries(d.items.map((i) => [i.id, i]));
  const queue = d.measure_next.map((id) => byId[id]).filter(Boolean);
  const chart = d.pipeline.map((r) => ({ ...r, band: [r.low, r.high] }));
  const name = (i: PackPlan) => `${i.year} ${i.make} ${i.model}`;

  return (
    <div className="page circ">
      <PageBanner label="Sustainability" title="Battery Circularity Planner">
        Routes every pack to its best next life, picks which battery is worth
        testing next, and forecasts when packs reach the second-life window. The
        model recommends; people decide.
      </PageBanner>

      <div className="circ-kpis">
        <div>
          <small>Kept on the road</small>
          <strong>{d.counts.keep + d.counts.disclose}</strong>
          <span>
            of {d.packs} packs, confident over {d.horizon_years} yrs
          </span>
        </div>
        <div>
          <small>Worth measuring</small>
          <strong>{d.counts.measure_first}</strong>
          <span>{d.counts.borderline} more borderline</span>
        </div>
        <div>
          <small>Second-life routes</small>
          <strong>{d.counts.second_life}</strong>
          <span>
            likely below {d.thresholds.second_life}% within {d.horizon_years}{" "}
            yrs
          </span>
        </div>
        <div>
          <small>Battery capacity in use</small>
          <strong>{range(d.mwh_in_use)}</strong>
          <span>MWh, retail-routed packs</span>
        </div>
        <div className="circ-kpi-green">
          <small>
            Embodied CO₂e kept in use <How k="embodied_co2" />
          </small>
          <strong>{range(d.embodied_t_co2e_in_use)}</strong>
          <span>tonnes of manufacturing footprint</span>
        </div>
      </div>

      <div className="circ-grid">
        <section className="card" aria-labelledby="measure-next">
          <div className="circ-card-head">
            <Crosshair size={18} />
            <h2 id="measure-next">Measure next</h2>
            <span className="badge mint">Value of information</span>
            <How k="value_of_reading" />
          </div>
          <p className="muted">
            Ranked by how much one diagnostic reading today would firm up the
            routing decision. Testing these first turns technician time into the
            most certainty.
          </p>
          {queue.length === 0 ? (
            <p>Every route is settled by current evidence.</p>
          ) : (
            <ol className="circ-queue">
              {queue.map((i) => (
                <li key={i.id}>
                  <div>
                    <Link to={"/vehicles/" + i.id}>
                      <strong>{name(i)}</strong>
                    </Link>
                    <small>
                      {i.stock} · {i.readings_used ?? 0} reading
                      {i.readings_used === 1 ? "" : "s"} ·{" "}
                      {i.likely
                        ? `leaning ${i.likely.toLowerCase()} (${Math.round((i.confidence ?? 0) * 100)}%)`
                        : "pack age unknown"}
                    </small>
                  </div>
                  <span className="circ-gain">
                    +{Math.round(i.value_of_reading * 100)} pts
                    {i.route_change_chance != null && (
                      <small>
                        {Math.round(i.route_change_chance * 100)}% may reroute
                      </small>
                    )}
                  </span>
                  {canCapture && (
                    <Link
                      className="button"
                      to={"/service/" + i.id + "/capture"}
                      aria-label={"Add reading for " + name(i)}
                    >
                      <Plus size={15} /> Reading
                    </Link>
                  )}
                </li>
              ))}
            </ol>
          )}
        </section>

        <section className="card" aria-labelledby="pipeline">
          <div className="circ-card-head">
            <BrainCircuit size={18} />
            <h2 id="pipeline">Second-life supply forecast</h2>
            <How k="second_life" />
          </div>
          <p className="muted">
            Nominal capacity expected to fall below {d.thresholds.second_life}%
            (cumulative), with an 80% band. Use it to line up stationary-storage
            and recycling partners before packs arrive.
          </p>
          <div
            className="circ-chart"
            role="img"
            aria-label={`By ${d.pipeline.at(-1)?.year}, about ${d.pipeline.at(-1)?.mwh} MWh from ${d.pipeline.at(-1)?.packs} packs`}
          >
            <ResponsiveContainer width="100%" height={230}>
              <ComposedChart
                data={chart}
                margin={{ top: 10, right: 12, bottom: 0, left: 0 }}
              >
                <CartesianGrid stroke="#e0dfd7" strokeDasharray="3 3" />
                <XAxis dataKey="year" fontSize={12} />
                <YAxis
                  fontSize={12}
                  allowDecimals
                  tickCount={5}
                  tickFormatter={(v: number) => v.toFixed(1)}
                  label={{
                    value: "MWh",
                    angle: -90,
                    position: "insideLeft",
                    offset: 26,
                    fontSize: 11,
                  }}
                />
                <Tooltip
                  formatter={(value: number | number[], n: string) =>
                    Array.isArray(value)
                      ? [`${value[0]}–${value[1]} MWh`, "80% band"]
                      : [`${value} MWh`, n]
                  }
                  labelFormatter={(y) => `By end of ${y}`}
                />
                <Area
                  dataKey="band"
                  stroke="none"
                  fill="#2563eb"
                  fillOpacity={0.15}
                  name="80% band"
                />
                <Line
                  dataKey="mwh"
                  stroke="#2563eb"
                  strokeWidth={2}
                  dot={{ r: 2 }}
                  name="Expected"
                />
              </ComposedChart>
            </ResponsiveContainer>
          </div>
          <small className="muted">
            About {d.pipeline.at(-1)?.packs} of {d.packs} packs by{" "}
            {d.pipeline.at(-1)?.year} if they stay with this fleet's trends.
          </small>
        </section>
      </div>

      <section className="card circ-table-card" aria-labelledby="routes">
        <div className="circ-card-head">
          <Recycle size={18} />
          <h2 id="routes">Route for every pack</h2>
          <How k="route" align="start" />
          <span className="circ-legend">
            {(Object.keys(ROUTE_NAME) as Route[]).map((k) => (
              <span key={k}>
                <i style={{ background: ROUTE_COLOR[k] }} /> {ROUTE_NAME[k]}
              </span>
            ))}
          </span>
        </div>
        <div className="circ-table-wrap">
          <table className="circ-table">
            <thead>
              <tr>
                <th scope="col">Vehicle</th>
                <th scope="col">Health now</th>
                <th scope="col">Recommendation</th>
                <th scope="col">Route probability ({d.horizon_years} yrs)</th>
                <th scope="col">To 70%</th>
                <th scope="col">Pack kWh</th>
                <th scope="col">Embodied t CO₂e</th>
              </tr>
            </thead>
            <tbody>
              {d.items.map((i) => (
                <tr key={i.id}>
                  <td>
                    <Link to={"/vehicles/" + i.id}>{name(i)}</Link>
                    <small>{i.stock}</small>
                  </td>
                  <td>{i.health_now != null ? `${i.health_now}%` : "—"}</td>
                  <td>
                    <span
                      className={"badge " + STATUS_TONE[i.status]}
                      title={i.reason}
                    >
                      {i.label}
                    </span>
                  </td>
                  <td>
                    <ProbabilityBar p={i.probabilities} />
                  </td>
                  <td>
                    {i.years_to_second_life != null
                      ? `~${yrs(i.years_to_second_life)}`
                      : "—"}
                  </td>
                  <td>{range(i.capacity_kwh)}</td>
                  <td>{range(i.embodied_t_co2e)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <footer className="circ-foot">
        <Leaf size={14} />
        <div>
          <p>{d.disclaimer}</p>
          <ul>
            {d.sources.map((s) => (
              <li key={s.url}>
                <a href={s.url} target="_blank" rel="noreferrer">
                  {s.label}
                </a>
              </li>
            ))}
          </ul>
        </div>
      </footer>
    </div>
  );
}

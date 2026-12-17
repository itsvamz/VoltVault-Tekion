import { useEffect, useState } from "react";
import { percent } from "./core";
import { How } from "./explain";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Scatter,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { BrainCircuit } from "lucide-react";

type Months = {
  pessimistic: number | null;
  expected: number | null;
  optimistic: number | null;
};

export type Forecast = {
  method: string;
  status: "updated" | "prior_only" | "unavailable";
  reason: string;
  warnings?: string[];
  needs_measured_test?: boolean;
  chances?: { months: number; above: Record<string, number> }[];
  life_test?: { cars: number; inside: number; label: string } | null;
  age_years?: number;
  age_basis?: string;
  estimate?: number;
  interval?: number[];
  evidence_weight?: number;
  readings_used?: number;
  annual_loss?: number;
  projections?: { months: number; estimate: number; interval: number[] }[];
  thresholds?: { percent: number; state: string; months: Months }[];
  now_age?: number;
  curve?: { age: number; mean: number; low: number; high: number }[];
  observations?: { age: number; value: number; date: string }[];
  prior: {
    slope: number;
    source: string;
    url: string;
    kind?: "health_model" | "fleet";
    km_per_year?: number;
  };
  domain?: { inside: boolean; message: string | null } | null;
  model_estimate?: {
    estimate: number;
    interval: number[];
    inside_training_range: boolean;
  } | null;
  disclaimer?: string;
};

function years(months: number | null) {
  if (months === null) return "20+";
  return (months / 12).toFixed(1);
}

function crossing(t: { state: string; months: Months }) {
  if (t.state === "at_or_below")
    return { value: "Now", range: "Already at or below" };
  if (t.state === "beyond_horizon")
    return { value: "20+ yrs", range: "Beyond the 20-year horizon" };
  return {
    value: `~${years(t.months.expected)} yrs`,
    range: `${years(t.months.pessimistic)}–${years(t.months.optimistic)} yrs`,
  };
}

export function ForecastCard({ f }: { f: Forecast }) {
  if (f.status === "unavailable" || f.estimate === undefined) return null;
  const [lo, hi] = f.interval!;
  const weight = Math.round((f.evidence_weight || 0) * 100);
  const curve = (f.curve || []).map((p) => ({ ...p, band: [p.low, p.high] }));
  const obs = f.observations || [];
  const lowest = Math.min(
    ...curve.map((p) => p.low),
    ...obs.map((o) => o.value),
    80,
  );
  const floor = Math.max(0, Math.floor((lowest - 2) / 5) * 5);
  // Explicit axes: with a separate Scatter dataset, Recharts' auto domain clips the curve.
  const maxAge = curve.length ? curve[curve.length - 1].age : 1;
  const xTicks = Array.from({ length: Math.floor(maxAge) + 1 }, (_, i) => i);
  const yTicks = Array.from(
    { length: (100 - floor) / 5 + 1 },
    (_, i) => floor + i * 5,
  );
  const eighty = f.thresholds?.find((t) => t.percent === 80);
  const above = (months: number, level: number) =>
    percent(f.chances?.find((c) => c.months === months)?.above[level] ?? 0);

  return (
    <section className="card forecast-card" aria-labelledby="forecast-title">
      <div className="forecast-head">
        <div>
          <div className="eyebrow">
            <BrainCircuit size={14} /> Battery forecast{" "}
            <How k="model_health" align="start" />
          </div>
          <h2 id="forecast-title">
            {f.estimate}%{" "}
            <small>
              likely {lo}–{hi}%
            </small>
          </h2>
          <p>{f.reason}</p>
          {f.domain && !f.domain.inside && f.status === "updated" && (
            <p className="forecast-model-only" data-testid="domain-guard">
              {f.domain.message}.
            </p>
          )}
          {f.needs_measured_test && (
            <p className="forecast-model-only" data-testid="measured-test">
              This pack is 7 or more years old, and few cars that old were in
              the training data. Ask for a measured capacity test before relying
              on this number.
            </p>
          )}
          {f.status === "updated" && f.model_estimate && (
            <p className="forecast-model-only">
              Age and mileage alone predicted {f.model_estimate.estimate}% (
              {f.model_estimate.interval.map(Math.round).join("–")}%)
              {f.model_estimate.inside_training_range
                ? ""
                : ", outside the model's training range"}
              .
            </p>
          )}
        </div>
        <span className="badge teal">Bayesian model</span>
      </div>

      {f.warnings?.map((w) => (
        <div className="warning" key={w}>
          {w}. The forecast range is widened until it is reviewed.
        </div>
      ))}

      <div
        className="forecast-weight"
        aria-label={`${weight}% from this vehicle's readings`}
      >
        <div className="forecast-weight-bar">
          <span style={{ width: `${weight}%` }} />
        </div>
        <div className="forecast-weight-legend">
          <span>
            <i className="dot vehicle" /> This vehicle's readings {weight}%
          </span>
          <span>
            <i className="dot fleet" />{" "}
            {f.prior.kind === "health_model" ? "Health model" : "Fleet average"}{" "}
            {100 - weight}%
          </span>
        </div>
      </div>

      <div
        className="forecast-chart"
        role="img"
        aria-label={`Forecast health over pack age, with an 80% range and ${f.observations?.length ?? 0} confirmed readings. Today about ${f.estimate}%.`}
      >
        <div aria-hidden="true">
          <ResponsiveContainer width="100%" height={220}>
            <ComposedChart
              data={curve}
              margin={{ top: 20, right: 12, bottom: 4, left: -12 }}
            >
              <CartesianGrid stroke="#e0dfd7" strokeDasharray="3 3" />
              <XAxis
                dataKey="age"
                type="number"
                domain={[0, maxAge]}
                ticks={xTicks}
                allowDataOverflow
                tickFormatter={(v: number) => `${v}y`}
                fontSize={12}
              />
              <YAxis
                domain={[floor, 100]}
                ticks={yTicks}
                allowDataOverflow
                tickFormatter={(v: number) => `${v}%`}
                fontSize={12}
              />
              <Tooltip
                formatter={(value: number | number[], name: string) =>
                  Array.isArray(value)
                    ? [`${value[0]}–${value[1]}%`, "Likely range"]
                    : [`${value}%`, name]
                }
                labelFormatter={(age: number) =>
                  `Pack age ${Number(age).toFixed(1)} years`
                }
              />
              <Area
                dataKey="band"
                stroke="none"
                fill="#0d9488"
                fillOpacity={0.15}
                name="Likely range"
              />
              <Line
                dataKey="mean"
                stroke="#0d9488"
                strokeWidth={2}
                dot={false}
                name="Expected health"
              />
              <Scatter
                data={obs}
                dataKey="value"
                fill="#16a34a"
                name="Confirmed reading"
              />
              <ReferenceLine
                x={f.now_age}
                stroke="#1b231f"
                strokeDasharray="4 4"
                label={{ value: "Today", fontSize: 11, position: "top" }}
              />
              <ReferenceLine
                y={80}
                stroke="#9f2a27"
                strokeDasharray="4 4"
                label={{
                  value: "80%",
                  fontSize: 11,
                  position: "insideTopRight",
                }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="forecast-grid">
        {f.projections?.map((p) => (
          <div key={p.months}>
            <small>In {p.months} months</small>
            <strong>{p.estimate}%</strong>
            <span>
              {p.interval[0]}–{p.interval[1]}%
            </span>
          </div>
        ))}
        {eighty && (
          <div>
            <small>Reaches 80%</small>
            <strong>{crossing(eighty).value}</strong>
            <span>{crossing(eighty).range}</span>
          </div>
        )}
        {f.chances && (
          <div data-testid="life-chance">
            <small>Chance above 80% in 3 years</small>
            <strong>{above(36, 80)}</strong>
            <span>
              {above(60, 80)} in 5 years; above 70% then: {above(60, 70)}
            </span>
          </div>
        )}
        <div>
          <small>Capacity loss</small>
          <strong>{f.annual_loss}%/yr</strong>
          <span>
            {f.prior.kind === "health_model"
              ? "expected for its mileage"
              : "fleet average"}{" "}
            {(-f.prior.slope).toFixed(1)}%/yr
          </span>
        </div>
      </div>

      <details>
        <summary>How this forecast works</summary>
        {f.prior.kind === "health_model" ? (
          <p>
            It starts from this car's own expected health: a model trained on
            real used EVs predicts it from age, mileage and pack size. Every
            confirmed reading then updates that estimate (Bayesian linear
            regression). Dashboard readings are corrected for the bias the model
            learned. Ranges cover 80% of likely outcomes.
          </p>
        ) : (
          <p>
            It starts from a published fleet average and updates it with every
            confirmed reading from this pack (Bayesian linear regression). With
            no readings it shows the fleet average for a pack of this age.
            Ranges cover 80% of likely outcomes.
          </p>
        )}
        <p>
          Pack age {f.age_years} years, from the {f.age_basis}.{" "}
          {f.readings_used} reading date
          {f.readings_used === 1 ? "" : "s"} used.
        </p>
        <p>
          {f.prior.kind === "health_model" ? "Health model" : "Fleet prior"}:{" "}
          <a href={f.prior.url} target="_blank" rel="noreferrer">
            {f.prior.source}
          </a>
        </p>
        {f.life_test && (
          <p data-testid="life-test">
            Years and chances are a guide, not a promise. On {f.life_test.label}
            , {f.life_test.inside} of {f.life_test.cars} hidden tests fell
            inside the 80% range.
          </p>
        )}
        <p className="muted">{f.disclaimer}</p>
      </details>
    </section>
  );
}

type Backtest = {
  packs: number;
  coverage: number | null;
  target_coverage: number;
  mean_abs_error: number | null;
  note: string;
  rows: {
    vehicle: string;
    stock?: string;
    name: string;
    held_out_date: string;
    predicted: number;
    interval: number[];
    actual: number;
    inside: boolean;
  }[];
};

/** Hold-out check: does the 80% range contain readings the model was not shown? */
export function ForecastBacktest({
  api,
}: {
  api: <T = any>(path: string) => Promise<T>;
}) {
  const [data, setData] = useState<Backtest | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Backtest>("/forecast/backtest").then(setData, (e) =>
      setError(String(e)),
    );
  }, [api]);
  if (error) return null;
  if (!data)
    return (
      <section className="card backtest-card" aria-busy="true">
        Checking forecast accuracy…
      </section>
    );
  const misses = data.rows.filter((r) => !r.inside);
  return (
    <section className="card backtest-card" aria-labelledby="backtest-title">
      <div className="how-title">
        <h2 id="backtest-title">How accurate is the forecast?</h2>
        <How k="backtest" />
      </div>
      {data.packs === 0 ? (
        <p className="muted">Needs packs with at least three reading dates.</p>
      ) : (
        <>
          <div className="backtest-figures">
            <div>
              <strong>{Math.round((data.coverage ?? 0) * 100)}%</strong>
              <small>
                of hidden readings fell inside the 80% range (target{" "}
                {Math.round(data.target_coverage * 100)}%)
              </small>
            </div>
            <div>
              <strong>{data.mean_abs_error} pts</strong>
              <small>average error of the central estimate</small>
            </div>
            <div>
              <strong>{data.packs}</strong>
              <small>packs tested</small>
            </div>
          </div>
          <p className="muted">
            {data.note} The demo fleet is synthetic, so treat this as a method
            check, not field validation.
          </p>
          {misses.length > 0 && (
            <>
              <h3>Outside the range</h3>
              <ul className="backtest-misses">
                {misses.map((r) => (
                  <li key={r.vehicle}>
                    <span>
                      {r.name} <small>{r.stock}</small>
                    </span>
                    <span>
                      predicted {r.interval[0]}–{r.interval[1]}%, read{" "}
                      {r.actual}%
                    </span>
                  </li>
                ))}
              </ul>
              <p className="muted">
                A reading above its range is often a sudden jump, which the
                evidence engine flags as a conflicting reading for review. A
                reading below it means the pack is losing capacity faster than
                its history predicted.
              </p>
            </>
          )}
        </>
      )}
    </section>
  );
}

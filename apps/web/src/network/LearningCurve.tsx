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
import page from "../../../api/app/data/network_page.json";
import { Badge } from "../core";
import "./network.css";

export type Curve = {
  test_cars: number;
  points: {
    cars: number;
    mean_abs_error: number;
    draw_interval_95: number[] | null;
    coverage: number;
  }[];
};

export const GREEN = "#155e47";
export const GRID = "#e0dfd7";
const n = (x: number) => x.toLocaleString("en-US");

export function Tip({ active, payload, label, x }: any) {
  if (!active || !payload?.length) return null;
  const p = payload[0].payload;
  return (
    <div className="net-tip">
      <strong>{x(label)}</strong>
      <br />
      {p.mean}
      {p.band && ` (${p.band[0]} to ${p.band[1]})`}
    </div>
  );
}

/** The shipped figures (scripts/ml/export_network_page.py), for the Technology page. */
export default function RealCarsCurve() {
  return <LearningCurve curve={page.learning_curve} />;
}

/** Error on real held-out cars by number of training cars. */
export function LearningCurve({ curve }: { curve: Curve }) {
  const points = curve.points.map((p) => ({
    ...p,
    mean: p.mean_abs_error,
    band: p.draw_interval_95,
  }));
  const first = points[0];
  const last = points[points.length - 1];
  return (
    <section className="tp-block" aria-labelledby="curve-title">
      <h3 id="curve-title">
        More cars, steadier estimates <Badge tone="green">Real cars</Badge>
      </h3>
      <p>
        Average error on {curve.test_cars} real cars kept out of training. It
        goes from {first.mean.toFixed(2)} points with {first.cars} cars to{" "}
        {last.mean.toFixed(2)} with {n(last.cars)}, and is nearly flat after
        500.
      </p>
      <div
        role="img"
        aria-label={`Average error by number of training cars: ${points.map((p) => `${p.cars} cars ${p.mean.toFixed(2)}`).join(", ")}`}
      >
        <div aria-hidden="true">
          <ResponsiveContainer width="100%" height={220}>
            <ComposedChart
              data={points}
              margin={{ top: 10, right: 24, bottom: 4, left: -16 }}
            >
              <CartesianGrid stroke={GRID} vertical={false} />
              <XAxis
                dataKey="cars"
                type="number"
                scale="log"
                domain={[50, 1645]}
                ticks={points.map((p) => p.cars)}
                tickFormatter={n}
                fontSize={12}
              />
              <YAxis
                domain={[2, 3]}
                ticks={[2, 2.25, 2.5, 2.75, 3]}
                fontSize={12}
              />
              <Tooltip content={<Tip x={(v: number) => `${n(v)} cars`} />} />
              <Area
                dataKey="band"
                fill={GREEN}
                fillOpacity={0.14}
                stroke="none"
                isAnimationActive={false}
              />
              <Line
                dataKey="mean"
                stroke={GREEN}
                strokeWidth={2}
                dot={{ r: 4, fill: GREEN }}
                isAnimationActive={false}
              />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      </div>
      <p className="net-note">
        Health points, by number of training cars. The band holds 95% of 20
        random draws. The scale starts at 2, not zero.
      </p>
    </section>
  );
}

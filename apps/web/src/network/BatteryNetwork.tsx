import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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
import { PageBanner } from "../PageBanner";
import { api, Badge, date, ErrorBox, friendlyError, Loading } from "../core";
import { FaultTable, Stat } from "./DataDrop";
import { useFeatures } from "./features";
import "./network.css";

type Way = "global" | "one_dealer" | "network";
type Overview = {
  learning_curve: {
    test_cars: number;
    points: {
      cars: number;
      mean_abs_error: number;
      draw_interval_95: number[] | null;
      coverage: number;
    }[];
  };
  harness: {
    pairs: number;
    results: Record<Way, { all: number; cold: number; coverage: number }>;
    reading_coverage: { cars: number; own_dealer: number; any_dealer: number };
    faults: {
      faults: {
        fault: string;
        injected: number;
        caught: number;
        missed: number;
      }[];
      injected: number;
      caught: number;
      recall: number;
      precision: number;
    };
  };
  cohorts: {
    name: string;
    cars: number;
    curve: { age: number; mean: number; low: number; high: number }[];
  }[];
  km_per_year: number;
  min_cars: number;
  ledger: { readings: number; cars: number; dealers: number } | null;
  model: {
    synthetic: boolean;
    cars: number;
    readings: number;
    dealers: number;
    cohorts: number;
    cohorts_of_30_or_more: number;
  } | null;
};

const GREEN = "#155e47";
const GRID = "#e0dfd7";
const n = (x: number) => x.toLocaleString("en-US");
const pct = (x: number) => (x * 100).toFixed(1) + "%";
const WAYS: [Way, string][] = [
  ["global", "Age, miles and pack only"],
  ["one_dealer", "One dealer's readings"],
  ["network", "All sharing rooftops"],
];

/** Battery Network: what sharing readings changes, on real cars and in the synthetic check. */
export function BatteryNetwork() {
  const role = (
    useQueryClient().getQueryData(["session"]) as { role: string } | undefined
  )?.role;
  const on = useFeatures();
  const q = useQuery({
    queryKey: ["network-overview"],
    queryFn: () => api<Overview>("/battery-network/overview"),
  });
  const d = q.data;
  return (
    <div className="page net-page">
      <PageBanner label="Battery Network" title="Battery Network">
        A reading taken at one rooftop helps the next rooftop in your dealer
        group that sees the car.
      </PageBanner>
      {q.isError && <ErrorBox error={friendlyError(q.error)} />}
      {q.isLoading && <Loading />}
      {on.battery_ledger && role === "manager" && <Sharing />}
      {d && (
        <>
          <Learning d={d} />
          <Harness d={d} />
          {!!d.cohorts.length && <Cohorts d={d} />}
        </>
      )}
    </div>
  );
}

function Sharing() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["network-consent"],
    queryFn: () =>
      api<{
        active: boolean;
        version: string;
        since: string | null;
        ready: boolean;
      }>("/battery-network/consent"),
  });
  const set = useMutation({
    mutationFn: (share: boolean) => api("/battery-network/consent", { share }),
    onSuccess: () => {
      for (const k of [
        "network-consent",
        "network-overview",
        "vehicle-ledger",
        "vehicle-estimate",
      ])
        qc.invalidateQueries({ queryKey: [k] });
    },
  });
  if (!q.data) return null;
  const { active, version, since, ready } = q.data;
  return (
    <section className="card" aria-labelledby="share-title">
      <h2 id="share-title">
        Share battery readings{" "}
        <Badge tone={active ? "green" : "neutral"}>
          {active ? "On" : "Off"}
        </Badge>
      </h2>
      <p>
        When this is on, your battery readings follow the car to other rooftops
        in your dealer group that also agreed (consented), and you see theirs.
        No customer, price or dealer name is shared. Turning it off deletes what
        you shared.
      </p>
      <button
        className={"btn " + (active ? "secondary" : "primary")}
        disabled={set.isPending || !ready}
        onClick={() => set.mutate(!active)}
      >
        {active ? "Stop sharing" : "Start sharing"}
      </button>
      <p className="net-note">
        Terms: {version}
        {since && `, agreed ${date(since)}`}
      </p>
      {set.isError && <ErrorBox error={friendlyError(set.error)} />}
    </section>
  );
}

function Tip({ active, payload, label, x }: any) {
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

function Learning({ d }: { d: Overview }) {
  const points = d.learning_curve.points.map((p) => ({
    ...p,
    mean: p.mean_abs_error,
    band: p.draw_interval_95,
  }));
  const first = points[0];
  const last = points[points.length - 1];
  return (
    <section className="card" aria-labelledby="curve-title">
      <h2 id="curve-title">
        More cars, steadier estimates <Badge tone="green">Real cars</Badge>
      </h2>
      <p>
        Average error on {d.learning_curve.test_cars} real cars kept out of
        training. It goes from {first.mean.toFixed(2)} points with {first.cars}{" "}
        cars to {last.mean.toFixed(2)} with {n(last.cars)}, and is nearly flat
        after 500. The main gain is that a small dealer no longer depends on
        which cars it happened to see.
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

function Cohorts({ d }: { d: Overview }) {
  return (
    <section className="card" aria-labelledby="cohort-title">
      <h2 id="cohort-title">
        How each group of cars fades{" "}
        {d.model?.synthetic && <Badge tone="amber">Synthetic data</Badge>}
      </h2>
      <p>
        Same make, model, year and pack. A group needs {d.min_cars} cars. Below
        that we use the make, then the model trained on real cars.
      </p>
      <div className="net-curves">
        {d.cohorts.map((c) => (
          <figure key={c.name} style={{ margin: 0 }}>
            <h3>{c.name}</h3>
            <small className="net-note">{n(c.cars)} cars</small>
            <div
              role="img"
              aria-label={`${c.name}: about ${c.curve[10].mean}% at 5 years, 80% range ${c.curve[10].low} to ${c.curve[10].high}`}
            >
              <div aria-hidden="true">
                <ResponsiveContainer width="100%" height={150}>
                  <ComposedChart
                    data={c.curve.map((p) => ({ ...p, band: [p.low, p.high] }))}
                    margin={{ top: 8, right: 8, bottom: 0, left: -22 }}
                  >
                    <CartesianGrid stroke={GRID} vertical={false} />
                    <XAxis
                      dataKey="age"
                      type="number"
                      domain={[0, 10]}
                      ticks={[0, 5, 10]}
                      tickFormatter={(v: number) => `${v}y`}
                      fontSize={12}
                    />
                    <YAxis
                      domain={[50, 100]}
                      ticks={[60, 80, 100]}
                      allowDataOverflow
                      fontSize={12}
                    />
                    <Tooltip
                      content={
                        <Tip x={(v: number) => `${v} years, health %`} />
                      }
                    />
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
                      dot={false}
                      isAnimationActive={false}
                    />
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
            </div>
          </figure>
        ))}
      </div>
      <p className="net-note">
        Health by age at {n(d.km_per_year)} km a year, with the 80% range. The
        six largest groups. Makes are fictional.
      </p>
    </section>
  );
}

function Harness({ d }: { d: Overview }) {
  const h = d.harness;
  return (
    <section className="card" aria-labelledby="harness-title">
      <h2 id="harness-title">
        Pipeline check <Badge tone="amber">Synthetic</Badge>
      </h2>
      <p>
        Six made-up dealers share readings, and we know the true health of every
        car. This checks that the pipeline works. It is not real-world accuracy.
      </p>
      <div className="net-stats">
        <Stat
          v={pct(h.reading_coverage.own_dealer)}
          t="of cars have a reading at their own dealer"
        />
        <Stat
          v={pct(h.reading_coverage.any_dealer)}
          t="have one at any sharing rooftop"
        />
        <Stat v={pct(h.faults.recall)} t="of planted faults caught" />
        {d.ledger && (
          <Stat
            v={n(d.ledger.readings)}
            t="readings in the shared ledger now"
          />
        )}
      </div>
      <div className="net-scroll">
        <table className="tbl">
          <thead>
            <tr>
              <th>Estimate from</th>
              <th className="num">Error, all cars</th>
              <th className="num">Error, no reading at this dealer</th>
              <th className="num">80% range holds</th>
            </tr>
          </thead>
          <tbody>
            {WAYS.map(([w, label]) => (
              <tr key={w}>
                <td>{label}</td>
                <td className="num">{h.results[w].all.toFixed(2)}</td>
                <td className="num">{h.results[w].cold.toFixed(2)}</td>
                <td className="num">{pct(h.results[w].coverage)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="net-note">Error is in health points, lower is better.</p>
      <FaultTable faults={h.faults.faults} />
    </section>
  );
}

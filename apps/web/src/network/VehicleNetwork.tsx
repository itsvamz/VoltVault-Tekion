import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, Badge, date } from "../core";
import { useFeatures } from "./features";
import "./network.css";

type Ledger = {
  consent: boolean;
  readings: {
    date: string;
    health: number;
    source: string;
    grade: string;
    synthetic: boolean;
  }[];
};
type Estimate =
  | { status: "unavailable"; reason: string }
  | {
      status: "ready";
      level: "cohort" | "make" | "global";
      cars: number;
      synthetic: boolean;
      estimate: number;
      interval: number[];
      annual_loss: number;
      own_weight: number;
      readings: number;
      shared_readings: number;
      min_cars: number;
      years_to_80: { years: number | null; range: (number | null)[] } | null;
    };

const SOURCE: Record<string, string> = {
  lab_test: "Independent test",
  scan_tool: "Diagnostic tool",
  dashboard: "Dashboard",
};

/** On the appraisal desk, beside the estimate in use. Neither card changes the offer. */
export default function VehicleNetwork({
  id,
  role,
}: {
  id: string;
  role: string;
}) {
  const on = useFeatures();
  const ledger = useQuery({
    queryKey: ["vehicle-ledger", id],
    queryFn: () => api<Ledger>(`/battery-network/vehicles/${id}/ledger`),
    enabled: !!on.battery_ledger,
    retry: false,
  });
  const estimate = useQuery({
    queryKey: ["vehicle-estimate", id],
    queryFn: () => api<Estimate>(`/battery-network/vehicles/${id}/estimate`),
    enabled: !!on.cohort_model,
    retry: false,
  });
  const l = ledger.data;
  const e = estimate.data;
  return (
    <>
      {e && (
        <section
          className="card"
          data-testid="network-estimate"
          aria-labelledby="net-est"
        >
          <h2 id="net-est">
            Network estimate{" "}
            {e.status === "ready" && e.synthetic && (
              <Badge tone="amber">Synthetic data</Badge>
            )}
          </h2>
          {e.status === "unavailable" ? (
            <p>{e.reason}.</p>
          ) : (
            <>
              <div className="net-stats">
                <div>
                  <strong>{e.estimate}%</strong>
                  <small>
                    health now, likely {e.interval[0]} to {e.interval[1]}%
                  </small>
                </div>
                <div>
                  <strong>{e.annual_loss}</strong>
                  <small>points lost a year</small>
                </div>
                {e.years_to_80 && (
                  <div>
                    <strong>
                      {e.years_to_80.years == null
                        ? "20+ yrs"
                        : `${e.years_to_80.years.toFixed(1)} yrs`}
                    </strong>
                    <small>until 80% health</small>
                  </div>
                )}
                <div>
                  <strong>{Math.round(e.own_weight * 100)}%</strong>
                  <small>
                    from this car's {e.readings}{" "}
                    {e.readings === 1 ? "reading" : "readings"}
                    {e.shared_readings > 0 &&
                      `, ${e.shared_readings} from other rooftops`}
                  </small>
                </div>
              </div>
              <p className="net-note">
                {e.level === "global"
                  ? `Fewer than ${e.min_cars} cars like this one in the network, so it starts from the model trained on ${e.cars.toLocaleString("en-US")} real cars.`
                  : `Starts from ${e.cars.toLocaleString("en-US")} cars of the same ${e.level === "cohort" ? "model, year and pack" : "make"}.`}{" "}
                For comparison only. It does not change the offer.
              </p>
            </>
          )}
        </section>
      )}
      {l && (
        <section
          className="card"
          data-testid="shared-ledger"
          aria-labelledby="net-led"
        >
          <h2 id="net-led">
            Readings from other rooftops in your dealer group
          </h2>
          {!l.consent ? (
            <p>
              Sharing is off for this dealer.{" "}
              {role === "manager" ? (
                <Link to="/battery-network">Turn it on</Link>
              ) : (
                "A manager can turn it on."
              )}
            </p>
          ) : !l.readings.length ? (
            <p>
              No other sharing rooftop in your dealer group has tested this car.
            </p>
          ) : (
            <div className="net-scroll">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Date</th>
                    <th className="num">Health</th>
                    <th>Source</th>
                    <th>Grade</th>
                    <th>From</th>
                  </tr>
                </thead>
                <tbody>
                  {l.readings.map((r) => (
                    <tr key={r.date + r.source}>
                      <td>{date(r.date)}</td>
                      <td className="num">{r.health}%</td>
                      <td>{SOURCE[r.source]}</td>
                      <td>{r.grade}</td>
                      <td>
                        Another rooftop in your dealer group (consented){" "}
                        {r.synthetic && <Badge tone="amber">Synthetic</Badge>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <p className="net-note">
                Shown for context. They do not change the offer.
              </p>
            </div>
          )}
        </section>
      )}
    </>
  );
}

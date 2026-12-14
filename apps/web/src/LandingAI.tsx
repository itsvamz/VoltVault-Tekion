import { useQuery } from "@tanstack/react-query";
import {
  BadgeDollarSign,
  Crosshair,
  MessageCircle,
  Recycle,
  ScanLine,
  TrendingUp,
} from "lucide-react";
import { MODEL_CARS } from "./facts";

const FEATURES = [
  {
    icon: BadgeDollarSign,
    title: "A fair battery price",
    body: "This pack vs a typical one, priced by kWh.",
  },
  {
    icon: TrendingUp,
    title: `Trained on ${MODEL_CARS.toLocaleString("en-US")} real EVs`,
    body: "Updated by every reading.",
  },
  {
    icon: Crosshair,
    title: "Which battery to test next",
    body: "Ranked by how much one reading changes the call.",
  },
  {
    icon: Recycle,
    title: "Second-life supply",
    body: "MWh of packs below 70%, year by year.",
  },
  {
    icon: ScanLine,
    title: "Reads the evidence",
    body: "Screen OCR and VIN barcode scan.",
  },
  {
    icon: MessageCircle,
    title: "Answers questions",
    body: "Quotes only the app's own figures.",
  },
];

type Route = "keep" | "disclose" | "second_life";

type Highlights = {
  horizon_years: number;
  packs: number;
  measure_next: number;
  embodied_t_co2e_in_use: [number, number];
  examples: {
    year: number;
    make: string;
    model: string;
    route: Route;
    label: string;
    probabilities: Record<Route, number>;
  }[];
};

const ROUTE_ORDER: Route[] = ["keep", "disclose", "second_life"];
const ROUTE_NAME: Record<Route, string> = {
  keep: "Retail",
  disclose: "Retail with disclosure",
  second_life: "Second life",
};
const ROUTE_SHORT: Record<Route, string> = {
  keep: "Retail",
  disclose: "Disclose",
  second_life: "Second life",
};

async function getHighlights(): Promise<Highlights> {
  const r = await fetch("/api/public/demo-highlights");
  if (!r.ok) throw new Error("highlights unavailable");
  return r.json();
}

/** Route chances for real packs in the demo fleet, read live from the API. */
function RouteFigure() {
  const { data } = useQuery({
    queryKey: ["demo-highlights"],
    queryFn: getHighlights,
    retry: false,
    staleTime: 60_000,
  });
  // No data, no figure: the landing page never shows hard-coded results.
  if (!data || data.examples.length === 0) return null;
  return (
    <figure className="lp-ai-routes">
      <figcaption>
        Route over the next {data.horizon_years} years, live demo fleet
      </figcaption>
      <table>
        <tbody>
          {data.examples.map((r) => (
            <tr key={r.route}>
              <th scope="row">{`${r.year} ${r.make} ${r.model}`}</th>
              <td>
                <div
                  className="lp-ai-bar"
                  role="img"
                  aria-label={ROUTE_ORDER.map(
                    (k) => `${ROUTE_NAME[k]} ${r.probabilities[k]}%`,
                  ).join(", ")}
                >
                  {ROUTE_ORDER.map((k) => (
                    <i
                      key={k}
                      className={"r-" + k}
                      style={{ width: r.probabilities[k] + "%" }}
                    />
                  ))}
                </div>
              </td>
              <td>{ROUTE_SHORT[r.route]}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="lp-ai-note">
        {data.measure_next} of {data.packs} packs are worth testing next. Packs
        kept on the road hold {data.embodied_t_co2e_in_use[0]}–
        {data.embodied_t_co2e_in_use[1]} t of manufacturing CO₂e.
      </p>
    </figure>
  );
}

/** How the models work, on the landing page. */
export function LandingAI() {
  return (
    <section id="ai" className="lp-ai" aria-labelledby="lp-ai-title">
      <div className="lp-ai-inner">
        <div className="lp-ai-head">
          <h2 id="lp-ai-title" className="lp-h2">
            Models that make the call
          </h2>
          <p>A range, not a guess. People make the final call.</p>
          <RouteFigure />
        </div>

        <dl className="lp-ai-list">
          {FEATURES.map(({ icon: Icon, title, body }) => (
            <div key={title}>
              <dt>
                <span className="lp-ai-icon" aria-hidden="true">
                  <Icon size={20} />
                </span>
                {title}
              </dt>
              <dd>{body}</dd>
            </div>
          ))}
        </dl>
      </div>
    </section>
  );
}

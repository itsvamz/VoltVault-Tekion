import {
  BadgeDollarSign,
  Crosshair,
  MessageCircle,
  Recycle,
  ScanLine,
  TrendingUp,
} from "lucide-react";

const FEATURES = [
  {
    icon: BadgeDollarSign,
    title: "A fair battery price",
    body: "This pack vs a typical one, priced by kWh.",
  },
  {
    icon: TrendingUp,
    title: "Health forecast with a range",
    body: "22,700-EV prior, updated by every reading.",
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

const ROUTES = [
  { car: "2024 Chevrolet Bolt EUV", p: [99, 1], label: "Retail" },
  { car: "2023 Chevrolet Bolt EV", p: [93, 7], label: "Retail" },
  { car: "2023 Hyundai Ioniq 5", p: [55, 44], label: "Measure first" },
];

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
          <figure className="lp-ai-routes">
            <figcaption>Route over the next 3 years, demo fleet</figcaption>
            <table>
              <tbody>
                {ROUTES.map((r) => (
                  <tr key={r.car}>
                    <th scope="row">{r.car}</th>
                    <td>
                      <div
                        className="lp-ai-bar"
                        role="img"
                        aria-label={`Retail ${r.p[0]}%, retail with disclosure ${r.p[1]}%`}
                      >
                        <i style={{ width: r.p[0] + "%" }} />
                        <i style={{ width: r.p[1] + "%" }} />
                      </div>
                    </td>
                    <td>{r.label}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </figure>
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

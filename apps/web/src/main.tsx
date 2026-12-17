import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Routes,
  Route,
  Link,
  useNavigate,
  useLocation,
  Navigate,
} from "react-router-dom";
import { QueryClientProvider, useQuery } from "@tanstack/react-query";
import {
  BatteryCharging,
  Cpu,
  Plug,
  Car,
  FileText,
  Settings,
  ArrowLeft,
  ChevronRight,
  Banknote,
  Factory,
  ShieldCheck,
  Check,
  Camera,
  Users,
  Wrench,
  Briefcase,
  ArrowRight,
  TrendingUp,
  Gauge,
  QrCode,
  Recycle,
  Sparkles,
  Share2,
  Upload,
} from "lucide-react";
import { HeroPack } from "./HeroBattery";
import { LandingAI } from "./LandingAI";
import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-mono/500.css";
import "./style.css";
import "./TekionSync.css";
import { qc, api, date, ErrorBox, Loading } from "./core";
import * as F from "./facts";
import {
  GreenServer,
  PaperNote,
  CarbonFlag,
  BatteryFlash,
  RouteIcon,
  PartsIcon,
  Leaf,
} from "./brand";

import { type Features, useFeatures } from "./network/features";

/** A page behind a flag: while it is off, its address goes to the dashboard like any unknown one. */
function IfOn({
  any,
  children,
}: {
  any: (keyof Features)[];
  children: React.ReactNode;
}) {
  const features = useFeatures();
  if (!Object.keys(features).length) return <Loading />;
  return any.some((k) => features[k]) ? (
    <>{children}</>
  ) : (
    <Navigate to="/work-queue" replace />
  );
}

const staff = () => import("./staff");
const page = <K extends keyof Awaited<ReturnType<typeof staff>>>(k: K) =>
  React.lazy(() =>
    staff().then((m) => ({ default: m[k] as React.ComponentType<any> })),
  );
const Dashboard = page("Dashboard");
const Queue = page("Queue");
const Detail = page("Detail");
const Capture = page("Capture");
const Reports = page("Reports");
const Preview = page("Preview");
const PublicReport = page("PublicReport");
const Sources = page("Sources");
const CircularityPage = React.lazy(() =>
  import("./Circularity").then((m) => ({ default: m.CircularityPage })),
);
const TekionSync = React.lazy(() =>
  import("./TekionSync").then((m) => ({ default: m.TekionSync })),
);
const DataDrop = React.lazy(() =>
  import("./network/DataDrop").then((m) => ({ default: m.DataDrop })),
);
const BatteryNetwork = React.lazy(() =>
  import("./network/BatteryNetwork").then((m) => ({
    default: m.BatteryNetwork,
  })),
);
const TechPlan = React.lazy(() =>
  import("./TechPlan").then((m) => ({ default: m.TechPlan })),
);

const LazyAssistant = React.lazy(() =>
  import("./Assistant").then((m) => ({ default: m.Assistant })),
);

/** The Ask AI button. The assistant (and its in-browser models) loads on first open. */
function AssistantLauncher() {
  const loc = useLocation();
  const [wanted, setWanted] = useState<{ question?: string } | null>(null);
  const session = useQuery({
    queryKey: ["session"],
    queryFn: () => api("/session"),
    retry: false,
  });
  useEffect(() => {
    if (wanted) return; // once loaded, the assistant listens for itself
    const onAsk = (e: Event) =>
      setWanted({ question: (e as CustomEvent<string | undefined>).detail });
    window.addEventListener("voltvault-ask", onAsk);
    return () => window.removeEventListener("voltvault-ask", onAsk);
  }, [wanted]);
  if (wanted)
    return (
      <React.Suspense fallback={null}>
        <LazyAssistant api={api} startOpen firstQuestion={wanted.question} />
      </React.Suspense>
    );
  if (loc.pathname.startsWith("/r/")) return null;
  return (
    <div
      className={
        "assistant-dock" +
        (session.data ? " in-app" : "") +
        (loc.pathname.startsWith("/service/") ? " on-capture" : "")
      }
    >
      <button
        type="button"
        className="assistant-fab extended"
        onClick={() => setWanted({})}
        aria-expanded={false}
        aria-label="Ask AI"
      >
        <Sparkles size={18} />
        <span>Ask AI</span>
      </button>
    </div>
  );
}

function App() {
  const loc = useLocation();
  const session = useQuery({
    queryKey: ["session"],
    queryFn: () => api("/session"),
    retry: false,
  });
  const [sessionExpired, setSessionExpired] = useState(false);
  const features = useFeatures(!!session.data);
  useEffect(() => {
    const expire = () => setSessionExpired(true);
    window.addEventListener("battery-session-expired", expire);
    return () => window.removeEventListener("battery-session-expired", expire);
  }, []);
  if (loc.pathname.startsWith("/r/"))
    return (
      <React.Suspense fallback={<Loading />}>
        <Routes>
          <Route path="/r/:token" element={<PublicReport />} />
        </Routes>
      </React.Suspense>
    );
  if (session.isPending) return <Loading />;
  if (!session.data || sessionExpired) {
    if (loc.pathname === "/technology")
      return (
        <React.Suspense fallback={<Loading />}>
          <TechPlan nav={<SiteNav />} footer={<SiteFooter />} />
        </React.Suspense>
      );
    // An expired staff session returns to sign-in with the unfinished capture preserved.
    if (sessionExpired && loc.pathname !== "/login")
      return <Navigate to="/login" replace state={{ from: loc.pathname }} />;
    return (
      <Routes>
        <Route
          path="/login"
          element={
            <Login
              sessionExpired={sessionExpired}
              onSignedIn={() => setSessionExpired(false)}
            />
          }
        />
        <Route path="*" element={<Landing sessionExpired={sessionExpired} />} />
      </Routes>
    );
  }
  const NAV = [
    { p: "/work-queue", t: "Dashboard", Icon: BatteryCharging },
    { p: "/vehicles", t: "Vehicles", Icon: Car },
    { p: "/reports", t: "Reports", Icon: FileText },
    { p: "/circularity", t: "Circularity", Icon: Recycle },
    { p: "/settings/sources", t: "Sources", Icon: Settings },
    { p: "/technology", t: "Technology", Icon: Cpu },
    ...(session.data.role === "manager"
      ? [{ p: "/tekion-sync", t: "Tekion data integration", Icon: Plug }]
      : []),
    ...(features.bulk_connector && session.data.role === "manager"
      ? [{ p: "/data-drop", t: "Data Drop", Icon: Upload }]
      : []),
    ...((features.battery_ledger || features.cohort_model) &&
    session.data.role !== "sales"
      ? [{ p: "/battery-network", t: "Network", Icon: Share2 }]
      : []),
  ];
  return (
    <div className="ws">
      <aside className="ws-side">
        <Link className="ws-brand" to="/work-queue">
          <VoltVaultLogo size={30} tile />
          <span>VoltVault</span>
        </Link>
        <nav className="ws-nav" aria-label="Main navigation">
          {NAV.map(({ p, t, Icon }) => {
            const active =
              loc.pathname === p ||
              loc.pathname.startsWith(p + "/") ||
              (p === "/work-queue" &&
                (loc.pathname === "/" || loc.pathname.startsWith("/service/")));
            return (
              <Link
                key={p}
                className={"ws-nav-item" + (active ? " active" : "")}
                to={p}
                aria-current={active ? "page" : undefined}
              >
                <Icon size={18} />
                <span>{t}</span>
              </Link>
            );
          })}
        </nav>
        <div className="ws-side-bottom">
          <div className="ws-dealer">
            <Leaf size={14} />
            <span>Northline Motors</span>
          </div>
          <span className="ws-date">{date(session.data.as_of)}</span>
          <button
            className="ws-logout"
            onClick={async () => {
              await api("/session/logout", {});
              qc.clear();
              location.assign("/");
            }}
          >
            Sign out
          </button>
        </div>
      </aside>
      <div className="ws-main">
        <main>
          <React.Suspense fallback={<Loading />}>
            <Routes>
              <Route path="/" element={<Dashboard />} />
              <Route path="/work-queue" element={<Dashboard />} />
              <Route path="/vehicles" element={<Queue all />} />
              <Route path="/vehicles/:id" element={<Detail />} />
              <Route path="/service/:id/capture" element={<Capture />} />
              <Route path="/reports" element={<Reports />} />
              <Route
                path="/circularity"
                element={<CircularityPage api={api} />}
              />
              <Route path="/reports/:id/preview" element={<Preview />} />
              <Route path="/settings/sources" element={<Sources />} />
              <Route path="/technology" element={<TechPlan />} />
              <Route path="/tekion-sync" element={<TekionSync api={api} />} />
              <Route
                path="/data-drop"
                element={
                  <IfOn any={["bulk_connector"]}>
                    <DataDrop />
                  </IfOn>
                }
              />
              <Route
                path="/battery-network"
                element={
                  <IfOn any={["battery_ledger", "cohort_model"]}>
                    <BatteryNetwork />
                  </IfOn>
                }
              />
              <Route path="*" element={<Navigate to="/work-queue" replace />} />
            </Routes>
          </React.Suspense>
        </main>
      </div>
      <nav
        className={"ws-mobile-nav" + (NAV.length > 7 ? " many" : "")}
        aria-label="Main navigation"
      >
        {NAV.map(({ p, t, Icon }) => {
          const active =
            loc.pathname === p ||
            loc.pathname.startsWith(p + "/") ||
            (p === "/work-queue" &&
              (loc.pathname === "/" || loc.pathname.startsWith("/service/")));
          return (
            <Link
              key={p}
              className={"ws-mob-item" + (active ? " active" : "")}
              to={p}
              aria-current={active ? "page" : undefined}
            >
              <Icon size={18} />
              <span>{t}</span>
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
const ROLES = [
  {
    role: "manager",
    icon: Briefcase,
    title: "Used-car manager",
    blurb:
      "Review evidence, set policy, accept or override appraisals, publish buyer reports.",
    can: [
      "Full appraisal desk",
      "Warranty & pricing policy",
      "Publish & revoke reports",
    ],
  },
  {
    role: "technician",
    icon: Wrench,
    title: "Service technician",
    blurb:
      "Capture and confirm battery readings from the service lane, by hand or photo.",
    can: [
      "Capture & confirm readings",
      "Photo upload + OCR",
      "Review the Timeline",
    ],
  },
  {
    role: "sales",
    icon: Users,
    title: "Sales associate",
    blurb:
      "Show a buyer the evidence: sanitized summaries and published reports only.",
    can: [
      "Read-only vehicle view",
      "Published buyer reports",
      "No internal pricing",
    ],
  },
];
function HeroBattery() {
  const bars = [92, 88, 85, 79, 74];
  return (
    <svg
      className="hero-batt"
      viewBox="0 0 200 120"
      fill="none"
      aria-hidden="true"
    >
      <rect
        x="10"
        y="20"
        width="160"
        height="90"
        rx="14"
        stroke="#2be3a1"
        strokeWidth="2.5"
        opacity="0.4"
      />
      <rect
        x="170"
        y="45"
        width="12"
        height="30"
        rx="4"
        fill="#2be3a1"
        opacity="0.3"
      />
      {bars.map((h, i) => (
        <rect
          key={i}
          x={24 + i * 28}
          y={94 - h * 0.7}
          width={18}
          height={h * 0.7}
          rx={4}
          fill={`rgba(43,227,161,${0.3 + i * 0.15})`}
          className="hero-bar"
          style={{ animationDelay: `${i * 0.12}s` }}
        />
      ))}
      <path d="M24 90 L150 90" stroke="rgba(255,255,255,0.1)" strokeWidth="1" />
    </svg>
  );
}
const PREVIEWS = [
  {
    id: "dashboard",
    tab: "Fleet dashboard",
    img: "/img/app-dashboard.jpg",
    alt: "VoltVault dashboard with test-next recommendations, circularity, second-life supply and fleet health",
    points: [
      {
        title: "Test these next",
        text: "Ranked by decision value",
        at: [19.8, 37.4],
      },
      { title: "Circularity", text: "CO\u2082e kept in use", at: [46.4, 37.4] },
      {
        title: "Second-life supply",
        text: "MWh below 70%, by year",
        at: [73, 37.4],
      },
    ],
  },
  {
    id: "appraisal",
    tab: "Vehicle appraisal",
    img: "/img/app-appraisal.jpg",
    alt: "VoltVault vehicle page with health range, projected life, Bayesian forecast and the appraisal offer",
    points: [
      {
        title: "Health range",
        text: "With an evidence grade",
        at: [19.7, 27.5],
      },
      {
        title: "Remaining life",
        text: "Years to 80% and 70%",
        at: [19.7, 67.9],
      },
      {
        title: "Offer",
        text: "Battery-adjusted, reason shown",
        at: [73.3, 30.8],
      },
    ],
  },
];
function ProductPreview() {
  const [active, setActive] = useState(PREVIEWS[0].id);
  const view = PREVIEWS.find((p) => p.id === active)!;
  return (
    <div className="lp-preview">
      <div
        className="lp-preview-tabs"
        role="tablist"
        aria-label="Product preview"
      >
        {PREVIEWS.map((p) => (
          <button
            key={p.id}
            role="tab"
            id={`lp-tab-${p.id}`}
            aria-selected={p.id === active}
            aria-controls="lp-preview-panel"
            className={p.id === active ? "on" : ""}
            onClick={() => setActive(p.id)}
          >
            {p.tab}
          </button>
        ))}
      </div>
      <div
        className="lp-preview-body"
        role="tabpanel"
        id="lp-preview-panel"
        aria-labelledby={`lp-tab-${active}`}
      >
        <figure className="lp-browser">
          <div className="lp-browser-bar" aria-hidden="true">
            <i />
            <i />
            <i />
            <span>VoltVault · Northline Motors</span>
          </div>
          <div className="lp-browser-shot">
            <img src={view.img} alt={view.alt} />
            {view.points.map((pt, i) => (
              <span
                key={pt.title}
                className="lp-pin"
                style={{ left: pt.at[0] + "%", top: pt.at[1] + "%" }}
                aria-hidden="true"
              >
                {i + 1}
              </span>
            ))}
          </div>
        </figure>
        <ol className="lp-preview-points">
          {view.points.map((pt, i) => (
            <li key={pt.title}>
              <span className="lp-pin static" aria-hidden="true">
                {i + 1}
              </span>
              <div>
                <strong>{pt.title}</strong>
                <span>{pt.text}</span>
              </div>
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}
/** "Charged orbit": a tilted cell with energy orbiting it. `tile` puts it on ink for light
 * backgrounds; `animated` makes the charge breathe and the spark orbit (off for reduced motion). */
function VoltVaultLogo({
  size = 32,
  tile = false,
  animated = false,
}: {
  size?: number;
  tile?: boolean;
  animated?: boolean;
}) {
  const g = "vv" + React.useId().replace(/:/g, "");
  const motion =
    animated &&
    !(
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches
    );
  const orbit = "M44 24A20 7.2 0 1 1 4 24A20 7.2 0 1 1 44 24";
  const mark = (
    <>
      <ellipse
        cx="24"
        cy="24"
        rx="20"
        ry="7.2"
        transform="rotate(-22 24 24)"
        stroke="#36E3CF"
        strokeWidth="2.2"
        opacity=".45"
      />
      <g transform="rotate(18 24 24)">
        <rect
          x="21.2"
          y="6.6"
          width="5.6"
          height="3.6"
          rx="1.3"
          fill={`url(#${g})`}
        />
        <rect
          x="17.6"
          y="9.6"
          width="12.8"
          height="29"
          rx="4.6"
          fill={`url(#${g})`}
        />
        <rect
          x="20.8"
          y="22"
          width="6.4"
          height="13"
          rx="2"
          fill="#0c1512"
          opacity=".28"
        >
          {motion && (
            <animate
              attributeName="y"
              values="33;14;33"
              dur="3s"
              repeatCount="indefinite"
            />
          )}
          {motion && (
            <animate
              attributeName="height"
              values="2;21;2"
              dur="3s"
              repeatCount="indefinite"
            />
          )}
        </rect>
      </g>
      <g transform="rotate(-22 24 24)">
        <path
          d="M4 24A20 7.2 0 0 0 44 24"
          stroke="#36E3CF"
          strokeWidth="2.2"
          strokeLinecap="round"
        />
        {motion ? (
          <circle r="2.7" fill="#E2FF4F">
            <animateMotion dur="2.6s" repeatCount="indefinite" path={orbit} />
          </circle>
        ) : (
          <circle cx="40" cy="28.5" r="2.7" fill="#E2FF4F" />
        )}
      </g>
    </>
  );
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="none"
      role="img"
      aria-label="VoltVault logo"
    >
      <defs>
        <linearGradient
          id={g}
          x1="6"
          y1="6"
          x2="42"
          y2="42"
          gradientUnits="userSpaceOnUse"
        >
          <stop stopColor="#E2FF4F" />
          <stop offset=".55" stopColor="#8CF27E" />
          <stop offset="1" stopColor="#36E3CF" />
        </linearGradient>
      </defs>
      {tile ? (
        <>
          <rect width="48" height="48" rx="11" fill="#10201B" />
          <g transform="translate(4 4) scale(.833)">{mark}</g>
        </>
      ) : (
        mark
      )}
    </svg>
  );
}
const ACDC = [
  {
    label: "Mostly AC charging",
    value: 100 - F.AC_LOSS_PER_YEAR * F.COMPARE_YEARS,
  },
  {
    label: "Heavy DC fast charging",
    value: 100 - F.DC_LOSS_PER_YEAR * F.COMPARE_YEARS,
  },
];

const SITE_LINKS = [
  ["problem", "Problem"],
  ["ai", "AI"],
  ["how", "How it works"],
  ["theme", "Theme"],
  ["sdgs", "SDGs"],
  ["roles", "Roles"],
  ["insights", "Insights"],
];

/** The public site's top bar, shared by the landing and Technology pages. */
function SiteNav() {
  const nav = useNavigate();
  const onTechnology = useLocation().pathname === "/technology";
  return (
    <header className="lp-nav">
      <div className="lp-nav-inner">
        <Link className="lp-brand" to="/">
          <VoltVaultLogo size={34} animated />{" "}
          <span className="vv-word">
            <b>Volt</b>Vault
          </span>
        </Link>
        <nav className="lp-nav-links" aria-label="Site">
          {SITE_LINKS.map(([id, label]) =>
            onTechnology ? (
              <Link key={id} to={`/#${id}`}>
                {label}
              </Link>
            ) : (
              <a key={id} href={`#${id}`}>
                {label}
              </a>
            ),
          )}
          <Link
            to="/technology"
            aria-current={onTechnology ? "page" : undefined}
          >
            Technology
          </Link>
        </nav>
        <button className="btn primary" onClick={() => nav("/login")}>
          Launch demo <ArrowRight size={15} />
        </button>
      </div>
    </header>
  );
}

/** The public site's footer, shared by the landing and Technology pages. */
function SiteFooter() {
  return (
    <footer className="lp-footer">
      <div className="lp-footer-inner">
        <div className="lp-footer-brand">
          <VoltVaultLogo size={24} />{" "}
          <span className="vv-word">
            <b>Volt</b>Vault
          </span>
        </div>
        <p>
          Independent Tek-Qubit hackathon concept, not affiliated with or
          endorsed by Tekion. The health model is trained on{" "}
          {F.MODEL_CARS.toLocaleString("en-US")} real used-EV battery tests
          (Zenodo, CC BY 4.0) and scored on cars it never saw; the Geotab fleet
          study is the fallback. The Northline Motors demo inventory is
          synthetic.
        </p>
      </div>
    </footer>
  );
}

function Landing({ sessionExpired }: { sessionExpired?: boolean }) {
  // Wake the serverless API while the visitor reads, so "Launch demo" is quick.
  useEffect(() => {
    fetch("/api/health").catch(() => undefined);
    // Arriving from another page's top bar, for example /#roles.
    const id = location.hash.slice(1);
    if (id) document.getElementById(id)?.scrollIntoView();
  }, []);
  const nav = useNavigate();
  const go = () => nav("/login");
  const STEPS = [
    {
      num: "01",
      icon: Camera,
      title: "Capture",
      desc: "Record battery health at every visit",
    },
    {
      num: "02",
      icon: TrendingUp,
      title: "Timeline",
      desc: "Build a sourced, auditable history",
    },
    {
      num: "03",
      icon: Gauge,
      title: "Appraise",
      desc: "Turn evidence into a fair offer",
    },
    {
      num: "04",
      icon: QrCode,
      title: "Report",
      desc: "Hand the buyer verifiable proof",
    },
  ];
  const THEME = [
    {
      icon: GreenServer,
      title: "EV Readiness Advisor for Dealers",
      desc: "Score a dealership's readiness for EV sales and service and recommend an investment roadmap",
      ours: false,
    },
    {
      icon: CarbonFlag,
      title: "Carbon Footprint Tracker for Dealer Operations",
      desc: "Track and visualize emissions from dealership operations, with reduction recommendations",
      ours: false,
    },
    {
      icon: PartsIcon,
      title: "Circular Parts Marketplace",
      desc: "Match recyclable or reconditioned parts across a dealer network",
      ours: false,
    },
    {
      icon: PaperNote,
      title: "Paperless Deal Jacket Impact Tracker",
      desc: "Quantify paper and ink savings from e-contracting adoption",
      ours: false,
    },
    {
      icon: BatteryFlash,
      title: "EV Trade-In Battery Health Estimator",
      desc: "Estimate a trade-in EV's battery health and remaining life from diagnostic and service history data, for fairer trade-in valuation and resale pricing",
      ours: true,
    },
    {
      icon: RouteIcon,
      title: "Green Delivery Route Optimizer",
      desc: "Optimize routing for loaner, shuttle and delivery vehicles, favoring EVs",
      ours: false,
    },
  ];
  return (
    <div className="lp">
      <SiteNav />

      {sessionExpired && (
        <div className="lp-alert" role="status">
          Session expired. Sign back in to continue.
        </div>
      )}

      {/* ---- Hero: image-driven ---- */}
      <section className="lp-hero">
        <div className="lp-hero-split">
          <div className="lp-hero-content">
            <span className="lp-hero-pill">
              <i aria-hidden="true" /> Built for the Tekion Tek-Qubit hackathon
            </span>
            <h1 className="lp-h1">
              Know your EV battery.
              <br />
              <span className="lp-h1-proof">Trust the proof.</span>
            </h1>
            <p className="lp-hero-sub">
              Battery health, remaining life and a fair trade-in price. Every
              number sourced.
            </p>
            <div className="lp-hero-cta">
              <button className="btn primary lg" onClick={go}>
                <BatteryCharging size={19} /> Try the live demo
              </button>
              <button
                className="btn outline lg"
                onClick={() =>
                  document
                    .getElementById("ai")
                    ?.scrollIntoView({ behavior: "smooth" })
                }
              >
                See the AI
              </button>
            </div>
            <ul className="lp-hero-proof" aria-label="Proof points">
              <li>
                <ShieldCheck size={16} aria-hidden="true" />
                <span>
                  Trained on{" "}
                  <strong>{F.MODEL_CARS.toLocaleString("en-US")}</strong> real
                  EVs
                </span>
              </li>
              <li>
                <Plug size={16} aria-hidden="true" />
                <span>
                  Works with <strong>Tekion</strong> DMS exports
                </span>
              </li>
              <li>
                <Check size={16} aria-hidden="true" />
                <span>
                  <strong>{F.TESTS_PASSING}</strong> tests passing
                </span>
              </li>
            </ul>
          </div>
          <HeroPack />
        </div>
      </section>

      {/* ---- The problem, in one strip ---- */}
      <section id="problem" className="lp-problem">
        <div className="lp-problem-inner">
          <div className="lp-problem-head">
            <span className="lp-eyebrow">The problem</span>
            <h2>Same EV, same age, different battery.</h2>
            <p>Trade-in desks price every pack as average.</p>
          </div>
          <figure
            className="lp-batt-compare"
            aria-label={`The same EV after ${F.COMPARE_YEARS} years: ${ACDC[0].value}% battery health with mostly AC charging, ${ACDC[1].value}% with heavy DC fast charging`}
          >
            {ACDC.map((c) => (
              <div className="lp-batt-row" key={c.label} aria-hidden="true">
                <span>{c.label}</span>
                <div className="lp-batt">
                  <i style={{ width: `${c.value}%` }} />
                </div>
                <b>{c.value}%</b>
              </div>
            ))}
            <figcaption>
              After {F.COMPARE_YEARS} years, at Geotab's measured rates
            </figcaption>
          </figure>
          <div className="lp-problem-stats">
            <a
              href="https://about.bnef.com/insights/clean-transport/lithium-ion-battery-pack-prices-fall-to-108-per-kilowatt-hour"
              target="_blank"
              rel="noopener noreferrer"
            >
              <Banknote size={20} aria-hidden="true" />
              <strong>
                $
                {(F.EXAMPLE_PACK_KWH * F.PACK_COST_PER_KWH).toLocaleString(
                  "en-US",
                )}
              </strong>
              <span>
                {F.EXAMPLE_PACK_KWH} kWh pack at ${F.PACK_COST_PER_KWH}/kWh ·
                BNEF
              </span>
            </a>
            <a
              href="https://core.ac.uk/works/11117360"
              target="_blank"
              rel="noopener noreferrer"
            >
              <Factory size={20} aria-hidden="true" />
              <strong>
                {F.EMBODIED_KG_PER_KWH[0]}–{F.EMBODIED_KG_PER_KWH[1]} kg
              </strong>
              <span>CO₂e to make each kWh · IVL</span>
            </a>
          </div>
        </div>
        <ul className="lp-brief-chips" aria-label="Theme 4 brief, answered">
          <li className="lead">Theme 4 brief</li>
          <li>
            <Gauge size={16} aria-hidden="true" /> Battery health
          </li>
          <li>
            <TrendingUp size={16} aria-hidden="true" /> Remaining life
          </li>
          <li>
            <BatteryCharging size={16} aria-hidden="true" /> Fair trade-in price
          </li>
        </ul>
      </section>

      {/* ---- Visual banner ---- */}
      <section className="lp-photo-band" aria-labelledby="lp-photo-title">
        <div className="lp-photo-card">
          <img
            src="/img/ev-phone.jpg"
            alt="Phone showing an EV charging app next to a charging car"
          />
          <div className="lp-photo-text">
            <h2 id="lp-photo-title">Charge level is not battery health.</h2>
            <p>VoltVault checks the real capacity, then prices it.</p>
          </div>
        </div>
      </section>

      <LandingAI />

      {/* ---- How it works: visual pipeline ---- */}
      <section id="how" className="lp-section lp-how">
        <div className="lp-section-head">
          <h2 className="lp-h2">From service lane to buyer report</h2>
        </div>
        <div className="lp-pipeline">
          {STEPS.map((s, i) => (
            <React.Fragment key={s.num}>
              {i > 0 && (
                <div className="lp-pipe-arrow">
                  <ChevronRight size={22} />
                </div>
              )}
              <div className="lp-pipe-step">
                <div className="lp-pipe-icon">
                  {React.createElement(s.icon, { size: 24 })}
                </div>
                <strong>{s.title}</strong>
                <span>{s.desc}</span>
              </div>
            </React.Fragment>
          ))}
        </div>
        <ProductPreview />
      </section>

      {/* ---- Theme: visual grid with real images ---- */}
      <section id="theme" className="lp-section lp-section-dark">
        <div className="lp-theme-row">
          <div className="lp-theme-left">
            <span className="kicker" style={{ color: "rgba(255,255,255,0.6)" }}>
              Theme 4: sustainability
            </span>
            <h2 className="lp-h2" style={{ color: "#fff" }}>
              Green tech for automotive retail
            </h2>
            <p
              style={{
                color: "rgba(255,255,255,0.65)",
                fontSize: 16,
                lineHeight: 1.6,
                marginTop: 8,
              }}
            >
              Six problem statements. VoltVault is the live prototype for{" "}
              <strong style={{ color: "#fff" }}>
                EV Trade-In Battery Health Estimator
              </strong>
              .
            </p>
            <img
              src="/img/ev-wireframe.png"
              alt="Digital wireframe of an electric vehicle"
              className="lp-theme-img"
            />
          </div>
          <div className="lp-theme-cards">
            {THEME.map((t) => (
              <div
                className={"lp-theme-chip" + (t.ours ? " ours" : "")}
                key={t.title}
              >
                <span className="lp-theme-chip-icon">
                  {React.createElement(t.icon as typeof Camera, { size: 18 })}
                </span>
                <div className="lp-theme-chip-text">
                  <span>{t.title}</span>
                  {t.ours && <small>{t.desc}</small>}
                </div>
                {t.ours && <span className="lp-theme-ours">Our build</span>}
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ---- SDG Goals section ---- */}
      <section id="sdgs" className="lp-section lp-section-cream">
        <div className="lp-section-head">
          <h2 className="lp-h2">Aligned with 5 SDGs</h2>
          <p
            style={{
              maxWidth: 560,
              margin: "0 auto",
              color: "var(--muted)",
              fontSize: 16,
              lineHeight: 1.6,
            }}
          >
            Longer battery life. Decisions on evidence.
          </p>
        </div>
        <div className="lp-sdg-row">
          {[7, 9, 11, 12, 13].map((n) => (
            <img
              key={n}
              src={`/img/sdg-${n}.png`}
              alt={`UN SDG ${n}`}
              className="lp-sdg-img"
            />
          ))}
        </div>
      </section>

      {/* ---- Impact numbers with visual ---- */}
      <section className="lp-section">
        <div className="lp-impact-hero">
          <img
            src="/img/ev-solar-station.png"
            alt="EVs at solar charging station"
            className="lp-impact-img"
          />
          <div className="lp-impact-content">
            <h2 className="lp-h2">Built to be audited</h2>
            <div className="lp-proof">
              <div className="lp-proof-card">
                <div
                  className="lp-ring"
                  role="img"
                  aria-label={`${F.HELD_OUT_COVERAGE_PCT}% of ${F.HELD_OUT_CARS} held-out real used EVs fell inside the health model's ${F.RANGE_TARGET_PCT}% range; the target is ${F.RANGE_TARGET_PCT}%`}
                  style={
                    { "--p": F.HELD_OUT_COVERAGE_PCT } as React.CSSProperties
                  }
                >
                  <span>{F.HELD_OUT_COVERAGE_PCT}%</span>
                </div>
                <div>
                  <strong>Hits its range on real cars</strong>
                  <p>
                    {F.HELD_OUT_LABEL}, held out of training and scored against
                    an independent battery test (target {F.RANGE_TARGET_PCT}%).
                  </p>
                </div>
              </div>
              <div className="lp-proof-card">
                <div
                  className="lp-scale"
                  role="img"
                  aria-label={`Average miss of ${F.fmt1(F.ERROR_WITH_READING)} points on a 0 to 100 health scale`}
                >
                  <i />
                  <b />
                  <span>±{F.fmt1(F.ERROR_WITH_READING)}</span>
                </div>
                <div>
                  <strong>
                    Misses by {F.fmt1(F.ERROR_WITH_READING)} points
                  </strong>
                  <p>
                    Average error with the car's own reading, on held-out cars (
                    {F.fmt1(F.ERROR_NO_READING)} from age and mileage alone).
                  </p>
                </div>
              </div>
              <div className="lp-proof-card wide">
                <span className="lp-pass">
                  <Check size={16} aria-hidden="true" /> {F.TESTS_PASSING} tests
                  passing
                </span>
                <ul className="lp-chips" aria-label="What the tests cover">
                  {[
                    "Evidence",
                    "Pricing",
                    "Forecast",
                    "Privacy",
                    "Tekion import",
                  ].map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
              </div>
              <div className="lp-proof-card wide">
                <span className="lp-pass alt">Public data</span>
                <ul className="lp-chips" aria-label="Public data sources">
                  {[
                    "NHTSA vPIC",
                    "NHTSA recalls",
                    "EPA",
                    "Used-EV battery tests",
                  ].map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* ---- Roles ---- */}
      <section id="roles" className="lp-section lp-section-cream">
        <div className="lp-section-head">
          <h2 className="lp-h2">Three roles, one workflow</h2>
          <p
            style={{
              maxWidth: 480,
              margin: "0 auto",
              color: "var(--muted)",
              fontSize: 16,
              lineHeight: 1.6,
            }}
          >
            Each role sees what its job needs, and nothing more.
          </p>
        </div>
        <div className="lp-roles">
          {ROLES.map((r) => (
            <button className="lp-role" key={r.role} onClick={go}>
              <div className="lp-role-icon">
                {React.createElement(r.icon, { size: 22 })}
              </div>
              <h3>{r.title}</h3>
              <ul className="lp-role-can">
                {r.can.map((c) => (
                  <li key={c}>
                    <Check size={13} /> {c}
                  </li>
                ))}
              </ul>
            </button>
          ))}
        </div>
      </section>

      {/* ---- Green Insights / News ---- */}
      <section id="insights" className="lp-section">
        <div className="lp-section-head">
          <h2 className="lp-h2">Further reading</h2>
          <p
            style={{
              maxWidth: 520,
              margin: "0 auto",
              color: "var(--muted)",
              fontSize: 16,
              lineHeight: 1.6,
            }}
          >
            The published sources behind VoltVault's models.
          </p>
        </div>
        <div className="lp-news-grid">
          {[
            {
              img: "/img/ev-green-car.jpg",
              tag: "Battery health",
              title: "How fast EV batteries actually lose capacity",
              desc: `${F.GEOTAB_EVS} EVs, ${F.GEOTAB_LOSS_PER_YEAR}% a year on average. Our fallback for replaced packs or unknown mileage.`,
              url: "https://www.geotab.com/press-release/ev-battery-health-degradation-fast-charging-study/",
            },
            {
              img: "/img/ev-solar-station.png",
              tag: "Battery cost",
              title: `Battery packs averaged $${F.PACK_COST_PER_KWH}/kWh in 2025`,
              desc: "Prices each point of battery health by pack size.",
              url: "https://about.bnef.com/insights/clean-transport/lithium-ion-battery-pack-prices-fall-to-108-per-kilowatt-hour",
            },
            {
              img: "/img/green-innovation.png",
              tag: "Circular economy",
              title: "A second life for retired EV batteries",
              desc: `Packs retire at ${F.SECOND_LIFE_WINDOW[0]}–${F.SECOND_LIFE_WINDOW[1]}%, then serve storage.`,
              url: "https://www.nrel.gov/transportation/battery-second-use-analysis.html",
            },
          ].map((article) => (
            <a
              key={article.title}
              href={article.url}
              target="_blank"
              rel="noopener noreferrer"
              className="lp-news-card"
            >
              <img src={article.img} alt="" className="lp-news-img" />
              <div className="lp-news-body">
                <span className="lp-news-tag">{article.tag}</span>
                <h3>{article.title}</h3>
                <p>{article.desc}</p>
                <span className="lp-news-link">
                  Read the source <ArrowRight size={14} />
                </span>
              </div>
            </a>
          ))}
        </div>
      </section>

      {/* ---- CTA ---- */}
      <section className="lp-section lp-cta-section lp-cta-green">
        <h2 className="lp-h2">Ready to see it in action?</h2>
        <p>Give used EV batteries a fair price and a second life.</p>
        <button className="btn primary" onClick={go}>
          Open the demo <ArrowRight size={16} />
        </button>
      </section>

      <SiteFooter />
    </div>
  );
}

function Login({
  sessionExpired,
  onSignedIn,
}: {
  sessionExpired?: boolean;
  onSignedIn: () => void;
}) {
  const loc = useLocation();
  const from = (loc.state as { from?: string } | null)?.from;
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  async function pick(role: string) {
    setBusy(role);
    setError("");
    try {
      await api("/session", { role });
      qc.clear();
      onSignedIn();
      window.location.assign(from || "/work-queue");
    } catch (e) {
      setError(String(e));
      setBusy("");
    }
  }
  return (
    <div className="login-page">
      <div className="login-left">
        <div className="login-left-content">
          <VoltVaultLogo size={56} animated />
          <h1 className="login-headline vv-word">
            <b>Volt</b>Vault
          </h1>
          <p className="login-lead">EV battery evidence workspace</p>
          <HeroBattery />
          <Link
            className="btn outline"
            to="/"
            style={{ alignSelf: "flex-start", marginTop: 16 }}
          >
            <ArrowLeft size={15} /> Home
          </Link>
        </div>
      </div>
      <div className="login-right">
        <div className="login-card">
          <h2 className="login-card-title">Select your role</h2>
          {sessionExpired && (
            <div className="error" role="status" style={{ marginBottom: 12 }}>
              Session expired. Your draft is saved locally.
            </div>
          )}
          <div className="login-roles">
            {ROLES.map((r) => (
              <button
                key={r.role}
                className="login-role-btn"
                disabled={!!busy}
                onClick={() => pick(r.role)}
              >
                <div className="login-role-icon">
                  {React.createElement(r.icon, { size: 20 })}
                </div>
                <div className="login-role-info">
                  <strong>{r.title}</strong>
                </div>
                <div className="login-role-arrow">
                  {busy === r.role ? "Opening…" : <ArrowRight size={16} />}
                </div>
              </button>
            ))}
          </div>
          <ErrorBox error={error} />
        </div>
      </div>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={qc}>
    <BrowserRouter>
      <App />
      <AssistantLauncher />
    </BrowserRouter>
  </QueryClientProvider>,
);

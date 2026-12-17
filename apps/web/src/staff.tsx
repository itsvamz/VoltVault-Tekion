import React, { useState } from "react";
import { CalcMap, How } from "./explain";
import {
  Link,
  useParams,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  BatteryCharging,
  Car,
  FileText,
  ArrowUpRight,
  ArrowLeft,
  Plus,
  Search,
  ShieldCheck,
  Clock,
  Check,
  Upload,
  Copy,
  Camera,
  Users,
  Wrench,
  Briefcase,
  ArrowRight,
  Sparkles,
  TrendingUp,
  Gauge,
  QrCode,
  ScanText,
  Download,
} from "lucide-react";
import { ForecastBacktest, ForecastCard } from "./forecast";
import { RealWorldCheck, SendToTekion, TekionConnector } from "./Integrations";
import { ModelHealth } from "./ModelHealth";
import { VinCheck } from "./vin";
import { VoiceButton } from "./Assistant";
import { CircularityCard } from "./Circularity";
import { AiCopilot } from "./AiCopilot";
import { AgentPanel, CaptureTasks } from "./AgentAppraisal";
import { PageBanner } from "./PageBanner";
import { prepareImage, readInBrowser, type PreparedImage } from "./vision";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ReferenceLine,
  PieChart,
  Pie,
  Cell,
  BarChart,
  Bar,
  Legend,
} from "recharts";
import {
  type Reading,
  type LifeThreshold,
  type Life,
  type Vehicle,
  type Report,
  type Payload,
  qc,
  api,
  money,
  moneyRange,
  percent,
  date,
  interval,
  monthsLabel,
  Badge,
  ErrorBox,
  Loading,
  friendlyError,
} from "./core";
import { CorrectReading, SourcePanel } from "./EvidenceTools";
import {
  ValuationEditor,
  PolicyEditor,
  WarrantyPanel,
  ExcludeReading,
} from "./Governance";
const VehicleNetwork = React.lazy(() => import("./network/VehicleNetwork"));

export function lifeRange(t: LifeThreshold) {
  if (!t.months_range) return "Not projectable";
  if (t.state === "at_or_below") return "At or below now";
  if (t.beyond_horizon) return "Beyond 20 yrs";
  const [lo, hi] = t.months_range;
  if (hi === 0) return "At or below now";
  if (t.open_ended)
    return lo === 0 ? "Now or later" : `${monthsLabel(lo)} or more`;
  return lo === 0
    ? `≤ ${monthsLabel(hi)}`
    : `${monthsLabel(lo)} – ${monthsLabel(hi)}`;
}
export function lifeMiles(t: LifeThreshold) {
  if (!t.miles_range) return "";
  const k = (n: number) => `${Math.round(n / 1000).toLocaleString()}k mi`;
  const [lo, hi] = t.miles_range;
  if (hi === 0) return "";
  if (t.open_ended) return lo === 0 ? "" : `${k(lo)} or more`;
  return lo === 0 ? `≤ ${k(hi)}` : `${k(lo)} – ${k(hi)}`;
}
export function LifeBlock({
  life,
  variant = "staff",
}: {
  life: Life;
  variant?: "staff" | "buyer";
}) {
  const lead = life.thresholds.find(
    (t) => t.state === "projected" && !t.beyond_horizon,
  );
  return (
    <section
      className={"life-block " + variant}
      aria-label="Projected usable life"
    >
      <div className="life-head">
        <small>
          Projected usable life{" "}
          {variant === "staff" && <How k="remaining_life" align="start" />}
        </small>
        <Badge tone={life.status === "projected" ? "teal" : "amber"}>
          {life.status === "projected"
            ? `${life.annual_loss_pp} pts/yr forecast`
            : life.status.replace(/_/g, " ")}
        </Badge>
      </div>
      {life.status === "projected" ? (
        <>
          {lead && (
            <p className="life-lead">
              At the forecast rate this pack stays above{" "}
              <strong>{lead.percent}%</strong> for about{" "}
              <strong>{lifeRange(lead)}</strong>
              {lifeMiles(lead) ? ` · ${lifeMiles(lead)}` : ""}.
            </p>
          )}
          <dl className="life-rows">
            {life.thresholds.map((t) => (
              <div key={t.percent}>
                <dt>
                  <strong>{t.percent}%</strong> {t.label}
                </dt>
                <dd>
                  {lifeRange(t)}
                  {t.miles_range && t.state !== "at_or_below" && (
                    <small>{lifeMiles(t)}</small>
                  )}
                </dd>
              </div>
            ))}
          </dl>
        </>
      ) : (
        <p className="life-lead">{life.reason}</p>
      )}
      {life.observed_trend && (
        <p className="life-note">
          Observed trend:{" "}
          {life.observed_trend.annual_loss_pp !== null
            ? `${life.observed_trend.annual_loss_pp} pts/yr from this pack's own readings.`
            : `not shown. ${life.observed_trend.reason}.`}
        </p>
      )}
      <p className="life-note">{life.disclaimer}</p>
    </section>
  );
}
export function healthTone(level: number | null | undefined): string {
  if (level == null) return "no";
  if (level >= 90) return "ex";
  if (level >= 75) return "go";
  if (level >= 50) return "fa";
  return "po";
}
export function healthColor(level: number | null | undefined): string {
  return "var(--hx-" + healthTone(level) + ")";
}
let meterSeq = 0;
// Compact health display: the likely range as text, plus a slim track (50–100%) that
// shows how wide the uncertainty is, with a tick at the 80% retail-confidence line.
export const RANGE_MIN = 50;
export const rangePos = (x: number) =>
  ((Math.max(RANGE_MIN, Math.min(100, x)) - RANGE_MIN) / (100 - RANGE_MIN)) *
  100;
export function HealthRange({
  interval: r,
}: {
  interval: number[] | null | undefined;
}) {
  const mid = r ? Math.round((r[0] + r[1]) / 2) : null;
  return (
    <div className="hrange" data-tone={healthTone(mid)}>
      <span className="hrange-value">
        {r ? `${r[0]}–${r[1]}%` : "No reading"}
      </span>
      <span
        className="hrange-track"
        role="img"
        aria-label={
          r
            ? `Likely health ${r[0]} to ${r[1]} percent`
            : "No health reading yet"
        }
        title="Likely health range (scale 50–100%). Tick marks the 80% retail-confidence line."
      >
        {r && (
          <span
            className="hrange-band"
            style={{
              left: rangePos(r[0]) + "%",
              width: Math.max(4, rangePos(r[1]) - rangePos(r[0])) + "%",
              background: healthColor(mid),
            }}
          />
        )}
        <i className="hrange-tick" style={{ left: rangePos(80) + "%" }} />
      </span>
    </div>
  );
}
export function HealthGauge({
  interval,
  size = 140,
  explain,
}: {
  interval: number[] | null;
  size?: number;
  explain?: string;
}) {
  const tone = healthTone(
    interval ? Math.round((interval[0] + interval[1]) / 2) : null,
  );
  const r = (size - 16) / 2;
  const circ = 2 * Math.PI * r;
  const text = interval ? `${interval[0]}–${interval[1]}%` : "Needs evidence";
  return (
    <div className="health-gauge-wrap" data-tone={tone}>
      <svg
        className="health-gauge"
        style={{ color: `var(--hx-${tone})` }}
        width={size}
        height={size}
        viewBox={`0 0 ${size} ${size}`}
        role="img"
        aria-label={`Estimated battery health: ${text}`}
      >
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          fill="none"
          stroke="#e5e9ed"
          strokeWidth={16}
          strokeLinecap="round"
        />
        {interval && (
          <circle
            cx={size / 2}
            cy={size / 2}
            r={r}
            fill="none"
            stroke="currentColor"
            strokeWidth={16}
            strokeLinecap="round"
            strokeDasharray={`${((circ * (interval[0] + interval[1])) / 200).toFixed(2)} ${circ.toFixed(2)}`}
            transform={`rotate(-90 ${size / 2} ${size / 2})`}
          />
        )}
      </svg>
      <div className="health-gauge-val">{text}</div>
      {explain && <span className="health-gauge-sub">{explain}</span>}
    </div>
  );
}
export function TrendStrip({
  readings,
  width = 150,
  height = 28,
}: {
  readings: Reading[];
  width?: number;
  height?: number;
}) {
  const pts = readings
    .filter((r) => r.state === "confirmed" && r.value != null)
    .map((r) => ({ v: r.value, t: Date.parse(r.date + "T12:00:00Z") }))
    .sort((a, b) => a.t - b.t);
  if (!pts.length) return null;
  const min = Math.min(...pts.map((p) => p.v));
  const max = Math.max(...pts.map((p) => p.v));
  const span = max - min || 10;
  const pad = 3;
  const d = pts
    .map((p, i) => {
      const x = pad + (i / Math.max(1, pts.length - 1)) * (width - pad * 2);
      const y = height - pad - ((p.v - min) / span) * (height - pad * 2);
      return `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const last = pts[pts.length - 1];
  const lastX = pts.length > 1 ? width - pad : Math.min(width - pad, pad + 4);
  const lastY = height - pad - ((last.v - min) / span) * (height - pad * 2);
  const id = "trend-" + ++meterSeq;
  return (
    <svg
      className="trend-strip"
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      preserveAspectRatio="none"
      role="img"
      aria-label="Battery health trend over recent confirmed readings"
      style={{ color: healthColor(last.v) }}
    >
      <defs>
        <linearGradient id={id}>
          <stop offset="0%" stopColor="currentColor" stopOpacity="0.25" />
          <stop offset="100%" stopColor="currentColor" stopOpacity="1" />
        </linearGradient>
      </defs>
      <path
        d={d}
        fill="none"
        stroke="currentColor"
        strokeWidth={2.4}
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx={lastX} cy={lastY} r={2} fill="currentColor" />
    </svg>
  );
}
export function WorkflowBanner() {
  const steps = [
    {
      icon: Camera,
      label: "Capture reading",
      hint: "Typed, or pulled from a diagnostic photo by on-device OCR, then reviewed.",
      dot: "dot-1",
    },
    {
      icon: TrendingUp,
      label: "Timeline history",
      hint: "Every reading becomes a dated, sourced observation; the engine makes an honest interval.",
      dot: "dot-2",
    },
    {
      icon: Gauge,
      label: "Appraisal",
      hint: "Evidence quality, warranty headroom and a transparent price breakdown.",
      dot: "dot-3",
    },
    {
      icon: QrCode,
      label: "Buyer report",
      hint: "Privacy-safe summary with a masked VIN and QR code.",
      dot: "dot-4",
    },
  ];
  return (
    <div
      className="workflow-banner"
      role="region"
      aria-label="How the evidence flows through the store"
    >
      {steps.map((s, i) => (
        <React.Fragment key={s.label}>
          <div className="wf-step">
            <span className={"wf-dot " + s.dot}>
              {React.createElement(s.icon, { size: 15 })}
            </span>
            <strong className="wf-label">{s.label}</strong>
            <span className="wf-hint">{s.hint}</span>
          </div>
          {i < steps.length - 1 && (
            <span className="wf-arrow" aria-hidden="true" />
          )}
        </React.Fragment>
      ))}
    </div>
  );
}
export function VehicleCard({ v, needs }: { v: Vehicle; needs: boolean }) {
  const h = v.assessment;
  const target = h.count
    ? "/vehicles/" + v.id
    : "/service/" + v.id + "/capture";
  return (
    <div className="vehicle-card">
      <div className="card-head">
        <Link className="vehicle-name" to={target}>
          <span className="car-icon">
            <Car size={22} />
          </span>
          <span>
            <strong>
              {/* Non-breaking hyphen keeps "Mach-E" on one line. */}
              {v.year} {v.make} {v.model.replace(/-/g, "\u2011")}
            </strong>
            <small>
              {v.stock} <span>·</span> {v.miles.toLocaleString()} mi
            </small>
          </span>
        </Link>
        <div className="health-col">
          <HealthRange interval={h.interval} />
          <Badge tone={needs ? "amber" : "teal"}>
            {needs ? "Needs review" : h.quality}
          </Badge>
          <small className="health-sub">
            {h.age_days != null
              ? `${h.age_days} days since the last reading`
              : "Start the Timeline"}
          </small>
        </div>
      </div>
      <div className="card-body">
        <TrendStrip readings={v.readings || []} />
        <div className="card-meta">
          <span>{v.scenario}</span>
          <Link className="row-action" to={target}>
            {h.count
              ? needs
                ? "Review evidence"
                : "Open appraisal"
              : "Capture reading"}
            <ArrowUpRight size={16} />
          </Link>
        </div>
      </div>
    </div>
  );
}
export function readLocalDraft(key: string) {
  try {
    const value = JSON.parse(localStorage.getItem(key) || "null");
    return value && typeof value === "object" && !Array.isArray(value)
      ? value
      : null;
  } catch {
    return null;
  }
}
export function DashWelcome({ role, name }: { role: string; name: string }) {
  const info: Record<
    string,
    { greeting: string; desc: string; Icon: typeof Briefcase }
  > = {
    manager: {
      greeting: "Appraisal Desk",
      desc: "Review evidence, set pricing policy, and publish buyer reports.",
      Icon: Briefcase,
    },
    technician: {
      greeting: "Service Lane",
      desc: "Capture battery readings and build sourced evidence histories.",
      Icon: Wrench,
    },
    sales: {
      greeting: "Sales Floor",
      desc: "Browse vehicle health summaries and share published reports with buyers.",
      Icon: Users,
    },
  };
  const r = info[role] || info.manager;
  return (
    <PageBanner label={`${name} · ${role}`} title={r.greeting}>
      {r.desc}
    </PageBanner>
  );
}
export function Dashboard() {
  const session = qc.getQueryData(["session"]) as
    | { role: string; dealer_name: string; as_of: string }
    | undefined;
  const role = session?.role || "manager";
  const q = useQuery({
    queryKey: ["vehicles"],
    queryFn: () => api<{ items: Vehicle[]; total: number }>("/vehicles"),
  });
  const rq = useQuery({
    queryKey: ["reports"],
    queryFn: () => api<Report[]>("/reports"),
    enabled: role !== "technician",
  });
  if (q.isPending) return <Loading />;
  const items = q.data?.items || [];
  const reports = rq.data || [];
  const needing = items.filter(
    (v) => v.assessment.quality === "limited",
  ).length;
  const healthy = items.filter(
    (v) => v.assessment.interval && v.assessment.interval[1] >= 85,
  ).length;
  const midpoints = items.flatMap((v) =>
    v.assessment.interval
      ? [Math.round((v.assessment.interval[0] + v.assessment.interval[1]) / 2)]
      : [],
  );
  const avg = midpoints.length
    ? Math.round(midpoints.reduce((a, b) => a + b, 0) / midpoints.length)
    : 0;
  const publishedReports = reports.filter(
    (r) => r.status === "published",
  ).length;

  const HEALTH_COLORS = ["#0e7a55", "#7fb89d", "#c58a1c", "#b42318"];
  const healthBuckets = (() => {
    const b = [
      { name: "Excellent (90%+)", value: 0 },
      { name: "Good (80–89%)", value: 0 },
      { name: "Fair (70–79%)", value: 0 },
      { name: "Poor (<70%)", value: 0 },
    ];
    items.forEach((v) => {
      if (!v.assessment.interval) return;
      const mid = (v.assessment.interval[0] + v.assessment.interval[1]) / 2;
      if (mid >= 90) b[0].value++;
      else if (mid >= 80) b[1].value++;
      else if (mid >= 70) b[2].value++;
      else b[3].value++;
    });
    return b.filter((x) => x.value > 0);
  })();
  const makeDistribution = (() => {
    const counts: Record<string, number> = {};
    items.forEach((v) => {
      counts[v.make] = (counts[v.make] || 0) + 1;
    });
    return Object.entries(counts)
      .sort((a, b) => b[1] - a[1])
      .slice(0, 6)
      .map(([make, count]) => ({ make, count }));
  })();
  const monthlyReadings = (() => {
    // Keyed by YYYY-MM so months sort chronologically, then labelled for display.
    const months: Record<string, number> = {};
    items.forEach((v) => {
      if (v.assessment.last)
        months[v.assessment.last.date.slice(0, 7)] =
          (months[v.assessment.last.date.slice(0, 7)] || 0) + 1;
    });
    return Object.entries(months)
      .sort(([a], [b]) => a.localeCompare(b))
      .slice(-6)
      .map(([ym, count]) => ({
        month: new Date(ym + "-15T12:00:00Z").toLocaleString("en-US", {
          month: "short",
          year: "numeric",
        }),
        count,
      }));
  })();

  if (role === "manager") {
    return (
      <div className="dash">
        <DashWelcome
          role={role}
          name={session?.dealer_name || "Northline Motors"}
        />
        <CaptureTasks api={api} />
        <AiCopilot api={api} role={role} />

        <div className="dash-kpi-row">
          <div className="dash-kpi">
            <span className="dash-kpi-num">{items.length}</span>
            <span className="dash-kpi-label">EVs onboard</span>
          </div>
          <div className="dash-kpi">
            <span className="dash-kpi-num">{healthy}</span>
            <span className="dash-kpi-label">Healthy packs</span>
          </div>
          <div className="dash-kpi accent">
            <span className="dash-kpi-num">{needing || 0}</span>
            <span className="dash-kpi-label">Need review</span>
          </div>
          <div className="dash-kpi">
            <span className="dash-kpi-num">{avg}%</span>
            <span className="dash-kpi-label">Avg health</span>
          </div>
        </div>

        <div className="dash-analytics">
          <div className="dash-chart-card">
            <h3>Fleet health</h3>
            <p className="sr-only">
              {healthBuckets.map((b) => `${b.name}: ${b.value}`).join(", ")}
            </p>
            <div aria-hidden="true">
              <ResponsiveContainer width="100%" height={220}>
                <PieChart accessibilityLayer={false}>
                  <Pie
                    rootTabIndex={-1}
                    data={healthBuckets}
                    cx="50%"
                    cy="50%"
                    innerRadius={55}
                    outerRadius={85}
                    paddingAngle={3}
                    dataKey="value"
                  >
                    {healthBuckets.map((_, i) => (
                      <Cell key={i} fill={HEALTH_COLORS[i]} />
                    ))}
                  </Pie>
                  <Tooltip />
                  <Legend verticalAlign="bottom" height={36} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div className="dash-chart-card">
            <h3>Inventory by make</h3>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart
                data={makeDistribution}
                layout="vertical"
                margin={{ left: 10, right: 20 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis type="number" tick={{ fontSize: 12 }} />
                <YAxis
                  dataKey="make"
                  type="category"
                  width={80}
                  tick={{ fontSize: 12 }}
                />
                <Tooltip />
                <Bar
                  dataKey="count"
                  fill="#0e7a55"
                  radius={[0, 3, 3, 0]}
                  barSize={16}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <div className="dash-chart-card">
            <h3>Latest reading, by month</h3>
            <ResponsiveContainer width="100%" height={220}>
              <BarChart
                data={monthlyReadings}
                margin={{ left: -10, right: 10 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar
                  dataKey="count"
                  fill="#0e7a55"
                  radius={[3, 3, 0, 0]}
                  barSize={22}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {needing > 0 && (
          <section className="dash-alert-card">
            <div className="dash-alert-icon">
              <Clock size={18} />
            </div>
            <div>
              <strong>
                {needing} vehicle{needing > 1 ? "s" : ""} need
                {needing === 1 ? "s" : ""} attention
              </strong>
              <small>
                Limited evidence: capture more readings or review existing
                evidence
              </small>
            </div>
            <Link to="/vehicles?view=needs" className="btn-minimal">
              Review →
            </Link>
          </section>
        )}

        <section className="dash-table-section">
          <div className="section-title">
            <h2>Recent vehicles</h2>
            <Badge>{items.length} in inventory</Badge>
          </div>
          <div className="table-wrap">
            <table className="tbl hide-pack-sm">
              <thead>
                <tr>
                  <th>Vehicle</th>
                  <th>Pack</th>
                  <th className="num">Health</th>
                  <th className="num">Last reading</th>
                  <th>Appraisal</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {items.slice(0, 10).map((v) => (
                  <tr key={v.id}>
                    <td>
                      <strong>
                        {v.year} {v.make} {v.model}
                      </strong>
                      <br />
                      <span className="body-small">
                        {v.stock} · {v.miles.toLocaleString()} mi
                      </span>
                    </td>
                    <td>
                      <span className="prod-chip">{v.pack}</span>
                    </td>
                    <td className="num">
                      {v.assessment.interval
                        ? `${v.assessment.interval[0]}–${v.assessment.interval[1]}%`
                        : "—"}
                    </td>
                    <td className="num">
                      {v.assessment.last ? date(v.assessment.last.date) : "—"}
                    </td>
                    <td>
                      {v.recommendation?.interval ? (
                        <Badge tone="teal">Ready</Badge>
                      ) : (
                        <Badge tone="amber">Pending</Badge>
                      )}
                    </td>
                    <td>
                      <Link to={"/vehicles/" + v.id} className="btn-minimal">
                        Open →
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {items.length > 10 && (
            <Link to="/vehicles" className="dash-table-more">
              View all {items.length} vehicles <ArrowRight size={14} />
            </Link>
          )}
        </section>
      </div>
    );
  }

  if (role === "technician") {
    const needCapture = items.filter(
      (v) => !v.assessment.interval || v.assessment.quality === "limited",
    );
    const recentlyRead = items.filter(
      (v) =>
        v.assessment.last &&
        v.assessment.age_days != null &&
        v.assessment.age_days <= 30,
    );
    return (
      <div className="dash">
        <DashWelcome
          role={role}
          name={session?.dealer_name || "Northline Motors"}
        />
        <CaptureTasks api={api} />
        <AiCopilot api={api} role={role} />
        <div className="dash-kpi-row">
          <div className="dash-kpi">
            <span className="dash-kpi-num">{items.length}</span>
            <span className="dash-kpi-label">EVs in lot</span>
          </div>
          <div className="dash-kpi accent">
            <span className="dash-kpi-num">{needCapture.length}</span>
            <span className="dash-kpi-label">Need capture</span>
          </div>
          <div className="dash-kpi">
            <span className="dash-kpi-num">{recentlyRead.length}</span>
            <span className="dash-kpi-label">Read in 30 days</span>
          </div>
          <div className="dash-kpi">
            <span className="dash-kpi-num">{avg}%</span>
            <span className="dash-kpi-label">Avg health</span>
          </div>
        </div>

        <div className="dash-analytics two">
          <div className="dash-chart-card">
            <h3>Fleet health</h3>
            <p className="sr-only">
              {healthBuckets.map((b) => `${b.name}: ${b.value}`).join(", ")}
            </p>
            <div aria-hidden="true">
              <ResponsiveContainer width="100%" height={200}>
                <PieChart accessibilityLayer={false}>
                  <Pie
                    rootTabIndex={-1}
                    data={healthBuckets}
                    cx="50%"
                    cy="50%"
                    innerRadius={50}
                    outerRadius={78}
                    paddingAngle={3}
                    dataKey="value"
                  >
                    {healthBuckets.map((_, i) => (
                      <Cell key={i} fill={HEALTH_COLORS[i]} />
                    ))}
                  </Pie>
                  <Tooltip />
                  <Legend verticalAlign="bottom" height={36} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </div>
          <div className="dash-chart-card">
            <h3>Latest reading, by month</h3>
            <ResponsiveContainer width="100%" height={200}>
              <BarChart
                data={monthlyReadings}
                margin={{ left: -10, right: 10 }}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis dataKey="month" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar
                  dataKey="count"
                  fill="#0e7a55"
                  radius={[3, 3, 0, 0]}
                  barSize={22}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        {needCapture.length > 0 && (
          <section className="dash-table-section">
            <div className="section-title">
              <h2>Capture queue</h2>
              <Badge tone="amber">{needCapture.length} pending</Badge>
            </div>
            <div className="table-wrap">
              <table className="tbl hide-pack-sm">
                <thead>
                  <tr>
                    <th>Vehicle</th>
                    <th>Pack</th>
                    <th>Status</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {needCapture.slice(0, 10).map((v) => (
                    <tr key={v.id}>
                      <td>
                        <strong>
                          {v.year} {v.make} {v.model}
                        </strong>
                        <br />
                        <span className="body-small">
                          {v.stock} · {v.miles.toLocaleString()} mi
                        </span>
                      </td>
                      <td>
                        <span className="prod-chip">{v.pack}</span>
                      </td>
                      <td>
                        {!v.assessment.interval ? (
                          <Badge tone="amber">No evidence</Badge>
                        ) : (
                          <Badge tone="amber">Limited</Badge>
                        )}
                      </td>
                      <td>
                        <Link
                          to={
                            v.assessment.count
                              ? "/vehicles/" + v.id
                              : "/service/" + v.id + "/capture"
                          }
                          className="btn-minimal"
                        >
                          {v.assessment.count ? "Open →" : "Capture →"}
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
        <section className="dash-table-section">
          <div className="section-title">
            <h2>All vehicles</h2>
            <Badge>{items.length} in inventory</Badge>
          </div>
          <div className="table-wrap">
            <table className="tbl hide-pack-sm">
              <thead>
                <tr>
                  <th>Vehicle</th>
                  <th>Pack</th>
                  <th className="num">Health</th>
                  <th className="num">Last reading</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {items.slice(0, 10).map((v) => (
                  <tr key={v.id}>
                    <td>
                      <strong>
                        {v.year} {v.make} {v.model}
                      </strong>
                      <br />
                      <span className="body-small">
                        {v.stock} · {v.miles.toLocaleString()} mi
                      </span>
                    </td>
                    <td>
                      <span className="prod-chip">{v.pack}</span>
                    </td>
                    <td className="num">
                      {v.assessment.interval
                        ? `${v.assessment.interval[0]}–${v.assessment.interval[1]}%`
                        : "—"}
                    </td>
                    <td className="num">
                      {v.assessment.last ? date(v.assessment.last.date) : "—"}
                    </td>
                    <td>
                      <Link to={"/vehicles/" + v.id} className="btn-minimal">
                        Open →
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {items.length > 10 && (
            <Link to="/vehicles" className="dash-table-more">
              View all {items.length} vehicles <ArrowRight size={14} />
            </Link>
          )}
        </section>
      </div>
    );
  }

  // Sales role
  return (
    <div className="dash">
      <DashWelcome
        role={role}
        name={session?.dealer_name || "Northline Motors"}
      />
      <AiCopilot api={api} role={role} />
      <div className="dash-kpi-row">
        <div className="dash-kpi">
          <span className="dash-kpi-num">{items.length}</span>
          <span className="dash-kpi-label">Vehicles available</span>
        </div>
        <div className="dash-kpi">
          <span className="dash-kpi-num">{healthy}</span>
          <span className="dash-kpi-label">Healthy packs</span>
        </div>
        <div className="dash-kpi">
          <span className="dash-kpi-num">{avg}%</span>
          <span className="dash-kpi-label">Avg health</span>
        </div>
        <div className="dash-kpi">
          <span className="dash-kpi-num">{publishedReports}</span>
          <span className="dash-kpi-label">Published reports</span>
        </div>
      </div>

      <div
        className="dash-analytics"
        style={{ gridTemplateColumns: "1fr 1fr" }}
      >
        <div className="dash-chart-card">
          <h3>Fleet health</h3>
          <p className="sr-only">
            {healthBuckets.map((b) => `${b.name}: ${b.value}`).join(", ")}
          </p>
          <div aria-hidden="true">
            <ResponsiveContainer width="100%" height={200}>
              <PieChart accessibilityLayer={false}>
                <Pie
                  rootTabIndex={-1}
                  data={healthBuckets}
                  cx="50%"
                  cy="50%"
                  innerRadius={50}
                  outerRadius={78}
                  paddingAngle={3}
                  dataKey="value"
                >
                  {healthBuckets.map((_, i) => (
                    <Cell key={i} fill={HEALTH_COLORS[i]} />
                  ))}
                </Pie>
                <Tooltip />
                <Legend verticalAlign="bottom" height={36} />
              </PieChart>
            </ResponsiveContainer>
          </div>
        </div>
        <div className="dash-chart-card">
          <h3>Inventory by make</h3>
          <ResponsiveContainer width="100%" height={200}>
            <BarChart
              data={makeDistribution}
              layout="vertical"
              margin={{ left: 10, right: 20 }}
            >
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis type="number" tick={{ fontSize: 12 }} />
              <YAxis
                dataKey="make"
                type="category"
                width={80}
                tick={{ fontSize: 12 }}
              />
              <Tooltip />
              <Bar
                dataKey="count"
                fill="#0e7a55"
                radius={[0, 3, 3, 0]}
                barSize={16}
              />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      {publishedReports > 0 && (
        <section className="dash-table-section">
          <div className="section-title">
            <h2>Buyer-ready reports</h2>
            <Badge tone="teal">{publishedReports} published</Badge>
          </div>
          <div className="table-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Vehicle</th>
                  <th className="num">Health</th>
                  <th>Status</th>
                  <th className="num">Generated</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {reports
                  .filter((r) => r.status === "published")
                  .map((r) => (
                    <tr key={r.id}>
                      <td>
                        <strong>{r.payload.vehicle}</strong>
                        <br />
                        <span className="body-small">
                          v{r.payload.version} · VIN {r.payload.vin}
                        </span>
                      </td>
                      <td className="num">
                        {r.payload.interval
                          ? `${r.payload.interval[0]}–${r.payload.interval[1]}%`
                          : "—"}
                      </td>
                      <td>
                        <Badge tone="teal">{r.status}</Badge>
                      </td>
                      <td className="num">{date(r.payload.as_of)}</td>
                      <td>
                        <Link
                          to={"/reports/" + r.id + "/preview"}
                          className="btn-minimal"
                        >
                          View →
                        </Link>
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
      <section className="dash-table-section">
        <div className="section-title">
          <h2>Vehicle inventory</h2>
          <Badge>{items.length} vehicles</Badge>
        </div>
        <div className="table-wrap">
          <table className="tbl">
            <thead>
              <tr>
                <th>Vehicle</th>
                <th className="num">Health</th>
                <th className="num">Last reading</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {items.slice(0, 10).map((v) => (
                <tr key={v.id}>
                  <td>
                    <strong>
                      {v.year} {v.make} {v.model}
                    </strong>
                    <br />
                    <span className="body-small">
                      {v.stock} · {v.miles.toLocaleString()} mi
                    </span>
                  </td>
                  <td className="num">
                    {v.assessment.interval
                      ? `${v.assessment.interval[0]}–${v.assessment.interval[1]}%`
                      : "—"}
                  </td>
                  <td className="num">
                    {v.assessment.last ? date(v.assessment.last.date) : "—"}
                  </td>
                  <td>
                    <Link to={"/vehicles/" + v.id} className="btn-minimal">
                      Open →
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {items.length > 10 && (
          <Link to="/vehicles" className="dash-table-more">
            View all {items.length} vehicles <ArrowRight size={14} />
          </Link>
        )}
      </section>
    </div>
  );
}

export function Queue({ all = false }: { all?: boolean }) {
  const role = (qc.getQueryData(["session"]) as { role: string })?.role;
  const q = useQuery({
    queryKey: ["vehicles"],
    queryFn: () => api<{ items: Vehicle[]; total: number }>("/vehicles"),
  });
  const [sp, setSp] = useSearchParams();
  const filter = sp.get("view") || (all ? "all" : "needs");
  const search = sp.get("q") || "";
  const make = sp.get("make") || "";
  const scenario = sp.get("scenario") || "";
  function set(k: string, v: string) {
    const n = new URLSearchParams(sp);
    n.set(k, v);
    setSp(n);
  }
  const vs = q.data?.items || [];
  const needs = (v: Vehicle) => v.assessment.quality === "limited";
  const shown = vs.filter(
    (v) =>
      (filter === "all" || (filter === "needs" ? needs(v) : !needs(v))) &&
      `${v.stock} ${v.vin} ${v.make} ${v.model}`
        .toLowerCase()
        .includes(search.toLowerCase()) &&
      (!make || v.make === make) &&
      (!scenario || v.scenario === scenario),
  );
  return (
    <div className="page">
      <PageBanner
        label="Work queue"
        title={all ? "Vehicle Inventory" : "EV Battery Appraisals"}
        actions={
          <Badge>
            <span className="dot" />{" "}
            {q.data
              ? `${q.data.total} vehicles in inventory`
              : "Loading inventory…"}
          </Badge>
        }
      >
        Turn service-lane evidence into your next informed decision.
      </PageBanner>
      <WorkflowBanner />
      {role !== "sales" && <CaptureTasks api={api} />}
      <section className="card queue-card">
        <div className="toolbar">
          <div className="segments">
            {[
              ["needs", "Needs action", vs.filter(needs).length],
              [
                "ready",
                "Ready for appraisal",
                vs.filter((v) => !needs(v)).length,
              ],
              ["all", "All vehicles", vs.length],
            ].map(([key, label, count]) => (
              <button
                key={key}
                aria-pressed={filter === key}
                onClick={() => set("view", String(key))}
                className={filter === key ? "selected" : ""}
              >
                {label}
                <span>{q.data ? count : "—"}</span>
              </button>
            ))}
          </div>
          <div className="search-row">
            <label className="search">
              <Search size={18} />
              <input
                aria-label="Search vehicles"
                placeholder="Search stock, VIN, make or model"
                value={search}
                onChange={(e) => set("q", e.target.value)}
              />
            </label>
            <select
              aria-label="Filter by make"
              value={make}
              onChange={(e) => set("make", e.target.value)}
            >
              <option value="">All makes</option>
              {[...new Set(vs.map((v) => v.make))].map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
            <select
              aria-label="Demo scenario"
              value={scenario}
              onChange={(e) => set("scenario", e.target.value)}
            >
              <option value="">All demo scenarios</option>
              {[...new Set(vs.map((v) => v.scenario))].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </div>
        </div>
        {q.isLoading ? (
          <Loading />
        ) : q.error ? (
          <>
            <ErrorBox error={String(q.error)} />
            <button onClick={() => q.refetch()}>Retry</button>
          </>
        ) : (
          <>
            <div className="vehicle-grid">
              {shown.map((v) => (
                <VehicleCard key={v.id} v={v} needs={needs(v)} />
              ))}
            </div>
            {!shown.length && (
              <div className="empty">
                <Search />
                <h2>No matching vehicles</h2>
                <p>Try another search or clear your filters.</p>
                <button onClick={() => setSp({ view: "all" })}>
                  Clear filters
                </button>
              </div>
            )}
            <div className="table-footer">
              Showing {shown.length} of {vs.length} vehicles{" "}
              <span>All distances in miles · USD</span>
            </div>
          </>
        )}
      </section>
      <div className="footnote">
        <ShieldCheck size={16} /> Battery health describes remaining usable
        capacity relative to its reference capacity. It is different from charge
        level.
      </div>
    </div>
  );
}
export function Chart({
  readings,
  events = [],
}: {
  readings: Reading[];
  events?: { date: string; type: string }[];
}) {
  const points = [...readings]
    .sort((a, b) => a.date.localeCompare(b.date))
    .map((r) => ({ ...r, time: new Date(r.date + "T12:00:00Z").getTime() }));
  const packs = [...new Set(points.map((r) => r.pack || "current"))];
  return (
    <>
      <div
        className="chart"
        role="img"
        aria-label="Confirmed battery health readings by elapsed date, on a zero to one hundred percent scale"
      >
        <ResponsiveContainer width="100%" height="100%">
          <LineChart
            data={points}
            margin={{ top: 16, right: 16, bottom: 8, left: -16 }}
          >
            <CartesianGrid
              strokeDasharray="3 4"
              vertical={false}
              stroke="#e5e9eb"
            />
            <XAxis
              type="number"
              dataKey="time"
              domain={["dataMin", "dataMax"]}
              tickFormatter={(v) =>
                new Date(v).toLocaleDateString("en-US", {
                  timeZone: "America/Chicago",
                  month: "short",
                  year: "2-digit",
                })
              }
              tick={{ fontSize: 11 }}
            />
            <YAxis domain={[0, 100]} unit="%" tick={{ fontSize: 11 }} />
            {events.map((e, i) => (
              <ReferenceLine
                key={i}
                x={new Date(e.date + "T12:00:00Z").getTime()}
                stroke="#8a9099"
                strokeDasharray="4 4"
                label={{
                  value: e.type,
                  position: "insideBottomRight",
                  fontSize: 10,
                }}
              />
            ))}
            <Tooltip
              labelFormatter={(v) => date(new Date(Number(v)).toISOString())}
            />
            {packs.map((pack, i) => (
              <Line
                key={pack}
                dataKey={(r) =>
                  (r.pack || "current") === pack ? r.value : null
                }
                name={pack + " pack · health %"}
                connectNulls={false}
                stroke={i ? "#b7bfbf" : "var(--teal)"}
                strokeWidth={2}
                dot={(p: any) => {
                  if (p.value === null || p.value === undefined)
                    return <g key={p.key} />;
                  const independent = p.payload.source === "Independent test";
                  return independent ? (
                    <rect
                      key={p.key}
                      x={p.cx - 4}
                      y={p.cy - 4}
                      width={8}
                      height={8}
                      fill="white"
                      stroke={i ? "#b7bfbf" : "var(--teal)"}
                      strokeWidth={2}
                    />
                  ) : (
                    <circle
                      key={p.key}
                      cx={p.cx}
                      cy={p.cy}
                      r={4}
                      fill="white"
                      stroke={i ? "#b7bfbf" : "var(--teal)"}
                      strokeWidth={2}
                    />
                  );
                }}
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
      <div className="legend">
        <span className="dot" /> ○ Diagnostic / transcription · □ Independent
        test <span>0–100% scale · Pack segments are separate</span>
      </div>
    </>
  );
}
export function Detail() {
  const role = (qc.getQueryData(["session"]) as { role: string })?.role;
  const { id } = useParams();
  const q = useQuery({
    queryKey: ["vehicle", id],
    queryFn: () => api<Vehicle>("/vehicles/" + id),
  });
  const nav = useNavigate();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState("");
  const [amount, setAmount] = useState("");
  const [tab, setTab] = useState("Timeline");
  const [notice, setNotice] = useState("");
  const [reportOperation] = useState(() => crypto.randomUUID());
  if (!q.data)
    return q.error ? <ErrorBox error={String(q.error)} /> : <Loading />;
  const v = q.data;
  const h = v.assessment;
  async function decide() {
    setBusy(true);
    try {
      await api("/vehicles/" + id + "/appraisals", {
        revision: v.revision,
        base: v.base,
        included: v.included,
        amount: amount ? Number(amount) : null,
        reason,
        operation_id: crypto.randomUUID(),
        decision_revision: v.decision_revision || 0,
        policy_version: v.policy.version,
      });
      setNotice("Appraisal saved with an immutable evidence snapshot.");
      await q.refetch();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function preview() {
    setBusy(true);
    try {
      const r = await api("/vehicles/" + id + "/reports", {
        operation_id: reportOperation,
        valid_days: 90,
      });
      nav("/reports/" + r.id + "/preview");
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function startIntake() {
    setBusy(true);
    setError("");
    try {
      const visit = await api<{ id: string }>(
        "/vehicles/" + id + "/intake-visit",
        {},
      );
      nav("/service/" + visit.id + "/capture");
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="page">
      <Link className="back" to="/work-queue">
        <ArrowLeft size={15} /> Work queue
      </Link>
      <PageBanner
        label={`${v.stock} · ${v.scenario}`}
        title={`${v.year} ${v.make} ${v.model}`}
        actions={
          role !== "sales" &&
          (v.evidence_state === "none" ? (
            <button
              className="button primary"
              onClick={startIntake}
              disabled={busy}
            >
              <Plus size={17} /> Add intake baseline
            </button>
          ) : (
            <Link className="button primary" to={"/service/" + id + "/capture"}>
              <Plus size={17} /> Add reading
            </Link>
          ))
        }
      >
        {v.miles.toLocaleString()} mi <span className="divider">·</span> VIN
        •••••••••••{v.vin.slice(-6)}{" "}
        <button
          className="icon-button"
          aria-label="Copy VIN"
          onClick={() => {
            navigator.clipboard.writeText(v.vin);
            setNotice("VIN copied");
          }}
        >
          <Copy size={14} />
        </button>
      </PageBanner>
      {role !== "sales" && v.evidence_state === "none" && (
        <div className="info">
          No battery evidence yet. Start with an intake baseline test, then
          capture a reading at each service visit so the buyer sees a history,
          not a single number.
        </div>
      )}
      {role !== "sales" && v.evidence_state === "baseline_only" && (
        <div className="warning">
          Acquisition baseline only: no dealer service history yet. The next
          service reading starts the trend a buyer can actually verify.
        </div>
      )}
      <div className="detail-grid">
        <div>
          <section className="card summary">
            <div className="health-overview">
              <div className="summary-top">
                <span>
                  Battery health from readings{" "}
                  <How k="measured_health" align="start" />
                </span>
                <div className="badge-row">
                  {v.evidence_state === "baseline_only" && (
                    <Badge tone="amber">Baseline only</Badge>
                  )}
                  <Badge tone={h.quality === "limited" ? "amber" : "teal"}>
                    {h.quality} evidence
                  </Badge>
                </div>
              </div>
              <HealthGauge
                interval={h.interval}
                explain="of reference capacity"
              />
              <p>{h.reason}</p>
              <div className="summary-bottom">
                <div>
                  <small>Last recorded reading</small>
                  <strong>
                    {h.last
                      ? `${h.last.value}% · ${date(h.last.date)}`
                      : "No confirmed reading"}
                  </strong>
                </div>
                <div>
                  <small>Next step</small>
                  <strong>{h.action}</strong>
                </div>
              </div>
            </div>
            <div className="summary-context">
              <div className="summary-facts">
                <div>
                  <small>Independent dates</small>
                  <strong>
                    {h.count} {h.count === 1 ? "reading" : "readings"}
                  </strong>
                </div>
                <div>
                  <small>Observed trend</small>
                  <strong>
                    {h.slope !== null
                      ? `${h.slope} pts/yr`
                      : "Needs 2 years of readings"}
                  </strong>
                </div>
              </div>
              <details>
                <summary>Why this estimate?</summary>
                <p>
                  Current pack, confirmed usable-capacity readings only. Source
                  allowances and age widen the interval. These are product
                  assumptions, not calibrated confidence bounds. Same-day tests
                  count as one independent date.
                </p>
                <p>
                  Selected measurement method:{" "}
                  {h.method || "Not enough evidence"}.{" "}
                  {h.exclusions?.length || 0} readings excluded for incompatible
                  methods or invalid source values.
                </p>
                <p>
                  An observed trend needs readings spanning at least 2 years
                  with no conflicts.{" "}
                  {h.slope !== null
                    ? `Observed slope: ${h.slope} percentage points/year.`
                    : "There is not enough consistent evidence for a trend."}
                </p>
                {h.scenarios.map((x) => (
                  <p key={x.months}>
                    {x.months}-month conditional scenario:{" "}
                    {interval(x.interval)}. Assumes continuation of the observed
                    trend.
                  </p>
                ))}
              </details>
              {h.warnings.map((w) => (
                <div className="warning" key={w}>
                  {w}
                </div>
              ))}
              {role === "manager" && (
                <a
                  className="button primary mobile-decision-link"
                  href="#appraisal-decision"
                >
                  Review appraisal <ArrowUpRight size={17} />
                </a>
              )}
            </div>
          </section>
          {v.life && <LifeBlock life={v.life} />}
          {v.forecast && <ForecastCard f={v.forecast} />}
          {role !== "sales" && (
            <React.Suspense fallback={null}>
              <VehicleNetwork id={v.id} role={role} />
            </React.Suspense>
          )}
          <CircularityCard plan={v.circularity} />
          <div className="tabs">
            {(role === "sales"
              ? ["Timeline", "Warranty"]
              : ["Timeline", "Warranty", "Sources", "Activity"]
            ).map((t) => (
              <button
                className={tab === t ? "selected" : ""}
                onClick={() => setTab(t)}
                key={t}
              >
                {t}
              </button>
            ))}
          </div>
          {tab === "Timeline" ? (
            <section className="card">
              <div className="section-title">
                <h2>Health timeline</h2>
                <Badge>{v.readings.length} recorded readings</Badge>
              </div>
              <p className="muted">
                A sourced history, from service visit to appraisal.
              </p>
              {v.readings.length ? (
                <Chart
                  events={v.events}
                  readings={v.readings.filter(
                    (r) =>
                      r.state === "confirmed" &&
                      (r.pack !== v.pack || h.input_ids.includes(r.id)),
                  )}
                />
              ) : (
                <div className="empty">
                  <BatteryCharging />
                  <h2>Start this vehicle’s history</h2>
                  <p>A confirmed capacity reading is the first step.</p>
                  {role !== "sales" && (
                    <button
                      className="button primary"
                      onClick={startIntake}
                      disabled={busy}
                    >
                      <Plus size={17} /> Add intake baseline
                    </button>
                  )}
                </div>
              )}
              {v.events.map((e) => (
                <div className="warning" key={e.id}>
                  <strong>
                    {date(e.date)} · {e.type}
                  </strong>
                  <p>{e.notes}</p>
                </div>
              ))}
              <h3>Evidence records</h3>
              <div className="evidence-list">
                {[...v.readings].reverse().map((r) => (
                  <div className="evidence" key={r.id}>
                    <span className="evidence-dot">
                      <Check size={14} />
                    </span>
                    <div>
                      <strong>
                        {r.value}% battery health <Badge>{r.pack} pack</Badge>
                        {r.origin === "intake" && (
                          <Badge tone="teal">Intake baseline</Badge>
                        )}
                      </strong>
                      <p>
                        {r.source} · {date(r.date)} ·{" "}
                        {r.miles.toLocaleString(undefined, {
                          maximumFractionDigits: 0,
                        })}{" "}
                        mi
                      </p>
                      <small>
                        {r.provenance} · {r.state} ·{" "}
                        {r.actor || "Source confirmed"}
                      </small>
                      {r.state === "confirmed" && role === "manager" ? (
                        <ExcludeReading
                          id={r.id}
                          revision={v.revision}
                          api={api}
                        />
                      ) : r.state !== "confirmed" ? (
                        <Badge tone="amber">
                          {r.state} · excluded from assessment
                        </Badge>
                      ) : null}
                      {role === "manager" &&
                        r.state !== "superseded" &&
                        r.pack === v.pack && (
                          <CorrectReading
                            r={r}
                            revision={v.revision}
                            api={api}
                          />
                        )}
                      <small>
                        {r.method ||
                          "BMS capacity estimate · legacy assumption"}{" "}
                        ·{" "}
                        {r.reference_basis ||
                          "Original usable capacity · legacy assumption"}
                      </small>
                      {r.exclusion_reason && (
                        <p>Exclusion: {r.exclusion_reason}</p>
                      )}
                      {r.amendment_reason && (
                        <p>Correction: {r.amendment_reason}</p>
                      )}
                      {r.attachment && (
                        <a
                          href={"/api/attachments/" + r.attachment}
                          target="_blank"
                        >
                          View original image
                        </a>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          ) : tab === "Warranty" ? (
            <WarrantyPanel key={v.id + v.revision} v={v} api={api} />
          ) : tab === "Sources" ? (
            <SourcePanel key={v.id + v.revision} v={v} api={api} />
          ) : (
            <section className="card">
              <h2>Activity</h2>
              {v.activity.length ? (
                v.activity.map((e) => (
                  <p key={e.id}>
                    {e.action}{" "}
                    <small className="line-note">
                      {e.actor} · {date(e.at)}
                    </small>
                  </p>
                ))
              ) : (
                <p>No dealer actions recorded yet.</p>
              )}
            </section>
          )}
        </div>
        {role === "manager" ? (
          <div className="appraisal-column">
            <section
              className="card appraisal"
              id="appraisal-decision"
              tabIndex={-1}
            >
              <div className="eyebrow">APPRAISAL DESK</div>
              <h2>Evidence into an offer</h2>
              <p>Illustrative dealer policy · {v.policy.version}</p>
              <div className="price-row">
                <span>Starting dealer appraisal</span>
                <strong>{money(v.base)}</strong>
              </div>
              <small>
                {v.base_source || "Synthetic dealer value"} · as of{" "}
                {date(v.base_effective_date || h.as_of)}
              </small>
              <div className="price-row">
                <span>
                  Battery adjustment{" "}
                  <How k="battery_adjustment" align="start" />
                </span>
                <strong>
                  {v.recommendation.adjustment
                    ? moneyRange(v.recommendation.adjustment)
                    : "Pending"}
                </strong>
              </div>
              <div className="price-row">
                <span>Uncertainty reserve</span>
                <strong>{money(v.recommendation.reserve)}</strong>
              </div>
              <div className="offer">
                <small>
                  Suggested appraisal{" "}
                  <How k="suggested_appraisal" align="start" />
                </small>
                <strong>
                  {v.recommendation.interval
                    ? moneyRange(v.recommendation.interval, " – ")
                    : "Obtain more evidence"}
                </strong>
              </div>
              {h.quality === "limited" && (
                <div className="quick-scan" data-testid="quick-scan">
                  <small>Next step: the evidence is thin</small>
                  {v.evidence_state === "none" ? (
                    <button
                      className="button primary"
                      onClick={startIntake}
                      disabled={busy}
                    >
                      Take a 1-minute scan now
                    </button>
                  ) : (
                    <Link
                      className="button primary"
                      to={"/service/" + id + "/capture"}
                    >
                      Take a 1-minute scan now
                    </Link>
                  )}
                </div>
              )}
              <details>
                <summary>Why this recommendation?</summary>
                <p>{v.recommendation.reason}</p>
                {v.recommendation.pricing ? (
                  <p>
                    In {v.recommendation.pricing.horizon_years} years this pack
                    is forecast at{" "}
                    {v.recommendation.pricing.health_at_horizon
                      .map(Math.round)
                      .join("–")}
                    % health (90% range, used for pricing). A typical car of
                    this age would be about{" "}
                    {v.recommendation.pricing.typical_at_horizon}%, which the
                    starting appraisal already assumes. Each point of difference
                    is worth {money(v.recommendation.pricing.per_point)} (
                    {v.recommendation.pricing.per_point_basis}
                    {v.recommendation.pricing.source.url && (
                      <>
                        ;{" "}
                        <a
                          href={v.recommendation.pricing.source.url}
                          target="_blank"
                          rel="noreferrer"
                        >
                          pack cost source
                        </a>
                      </>
                    )}
                    ), capped at ±{money(v.policy.cap)}.
                  </p>
                ) : (
                  <p>
                    Reference health {v.policy.reference_health}%;{" "}
                    {money(v.policy.dollars_per_point)} per percentage point,
                    capped at ±{money(v.policy.cap)}. Unvalidated dealer demo
                    assumptions. Warranty does not add a premium.
                  </p>
                )}
                {v.recommendation.uncapped && (
                  <p data-testid="uncapped">
                    The dealer cap limits this. Without it the battery would
                    move the offer by {moneyRange(v.recommendation.uncapped)}.
                  </p>
                )}
                {v.recommendation.pricing?.replacement && (
                  <p data-testid="replacement-risk">
                    Chance of falling below{" "}
                    {v.recommendation.pricing.replacement.below}% in that time
                    without warranty cover:{" "}
                    {percent(v.recommendation.pricing.replacement.chance)} for
                    this pack,{" "}
                    {percent(
                      v.recommendation.pricing.replacement.typical_chance,
                    )}{" "}
                    for a typical car. With a{" "}
                    {money(v.recommendation.pricing.replacement.pack_cost)}{" "}
                    pack, that difference moves the offer by{" "}
                    {money(v.recommendation.pricing.replacement.amount)}.{" "}
                    {v.recommendation.pricing.replacement.warranty_months
                      ? `Verified battery warranty covers the next ${v.recommendation.pricing.replacement.warranty_months} months.`
                      : "No verified battery warranty, so none is counted."}
                  </p>
                )}
                {v.recommendation.pricing?.price_model && (
                  <p className="muted small" data-testid="price-model">
                    {v.recommendation.pricing.price_model.applied === "model_p"
                      ? "Priced with Model P"
                      : "Priced with the pricing rule"}
                    : {v.recommendation.pricing.price_model.reason}.
                  </p>
                )}
                <p>Base already includes battery: {v.included}.</p>
                {!v.recommendation.pricing &&
                  v.life?.status === "projected" &&
                  v.life.thresholds[0] && (
                    <p>
                      Pack projection: the {v.life.thresholds[0].percent}%
                      pricing reference is about{" "}
                      {lifeRange(v.life.thresholds[0])} away at the forecast
                      rate. Remaining life informs the decision; it does not
                      change the policy coefficients.
                    </p>
                  )}
              </details>
              <SendToTekion id={v.id} ready={!!h.interval} api={api} />
              <ValuationEditor key={v.id + v.revision} v={v} api={api} />
              {h.quality === "limited" && (
                <div className="warning">
                  Obtain more evidence. Proceeding requires a review reason.
                </div>
              )}
              <label>
                Override amount (optional)
                <input
                  type="number"
                  value={amount}
                  onChange={(e) => setAmount(e.target.value)}
                  placeholder="USD"
                />
              </label>
              <label>
                Review / override reason
                <textarea
                  value={reason}
                  onChange={(e) => setReason(e.target.value)}
                  placeholder="Explain your decision when review is needed"
                />
              </label>
              <button
                className="primary wide"
                disabled={busy || !v.recommendation.interval}
                onClick={decide}
              >
                {amount ? "Save override" : "Accept appraisal"}
                <Check size={16} />
              </button>
              <ErrorBox error={error} />
              <div role="status" className="success">
                {notice}
              </div>
            </section>
            <AgentPanel key={v.id} vehicleId={v.id} api={api} />
            {v.decisions.map((d) => (
              <section className="card" key={d.id}>
                <Badge tone="teal">Accepted · {money(d.accepted)}</Badge>
                <p>{date(d.at)}</p>
                {d.customer_note && <p className="muted">{d.customer_note}</p>}
                {d.newer_evidence && (
                  <div className="warning">
                    Newer evidence or appraisal inputs are available. This
                    accepted offer is unchanged.
                  </div>
                )}
              </section>
            ))}
            <section className="card report-callout">
              <FileText />
              <h3>Carry the evidence forward</h3>
              <p>Create a privacy-safe buyer report from this assessment.</p>
              <button className="wide" disabled={busy} onClick={preview}>
                Preview battery report <ArrowUpRight size={16} />
              </button>
            </section>
          </div>
        ) : (
          <section className="card">
            <h2>Evidence workspace</h2>
            <p>
              {role === "technician"
                ? "Capture and review service evidence here. Managers handle appraisal decisions and report publication."
                : "Read-only vehicle summary. Open Reports to view published buyer reports."}
            </p>
            <Link className="button" to="/reports">
              View reports
            </Link>
          </section>
        )}
      </div>
    </div>
  );
}
export function Capture() {
  const asOf =
    (qc.getQueryData(["session"]) as { as_of: string })?.as_of ||
    new Date().toISOString().slice(0, 10);
  const role = (qc.getQueryData(["session"]) as { role: string })?.role;
  const { id } = useParams();
  const nav = useNavigate();
  const visit = useQuery({
    queryKey: ["visit", id],
    queryFn: () =>
      api<{
        id: string;
        vehicle: string;
        ro: string;
        state: string;
        kind?: string;
      }>("/service-visits/" + id),
    enabled: role !== "sales",
  });
  const vehicleId = visit.data?.vehicle || id;
  const isIntake = visit.data?.kind === "intake";
  const q = useQuery({
    queryKey: ["vehicle", vehicleId],
    queryFn: () => api<Vehicle>("/vehicles/" + vehicleId),
    enabled: !!visit.data,
  });
  const key = "capture-" + id;
  const [f, setF] = useState(
    () =>
      readLocalDraft(key) || {
        value: "",
        measurement: "ambiguous",
        date: asOf,
        odometer: "",
        unit: "mi",
        source: "OEM diagnostic tool",
        basis: "usable capacity",
        notes: "",
        method: "BMS capacity estimate",
        reference_basis: "Original usable capacity",
        temperature_c: "",
        soc_at_measurement: "",
      },
  );
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [upload, setUpload] = useState<{
    id: string;
    url: string;
    message: string;
    extraction?: string;
    transcript?: string;
    engine?: string;
    flags?: string[];
  } | null>(() => readLocalDraft(key + "-attachment"));
  const [prepared, setPrepared] = useState<PreparedImage | null>(null);
  const [ocrProgress, setOcrProgress] = useState<number | null>(null);
  const ai = useQuery({
    queryKey: ["ai-status"],
    queryFn: () => api<{ vision: boolean; model: string | null }>("/ai/status"),
    enabled: role !== "sales",
    staleTime: 60_000,
  });
  const [captureMethod, setCaptureMethod] = useState<"manual" | "photo">(() =>
    readLocalDraft(key + "-attachment") ? "photo" : "manual",
  );
  const [success, setSuccess] = useState(false);
  function change(k: string, value: string) {
    const n = { ...f, [k]: value };
    setF(n);
    localStorage.setItem(key, JSON.stringify(n));
  }
  // Every reader returns the same shape from the server-side safety parser.
  function applyExtraction(x: any) {
    const reviewed = {
      ...upload!,
      message: x.message,
      transcript: x.transcript,
      engine: x.engine,
      flags: x.review_flags,
    };
    setUpload(reviewed);
    localStorage.setItem(key + "-attachment", JSON.stringify(reviewed));
    if (x.status === "review") {
      const n = {
        ...f,
        value: x.value === null ? "" : String(x.value),
        measurement: x.measurement,
        date: x.date || f.date,
        odometer: x.odometer !== null ? String(x.odometer) : f.odometer,
        unit: x.unit || f.unit,
      };
      setF(n);
      localStorage.setItem(key, JSON.stringify(n));
    }
  }
  async function imageBlob(): Promise<Blob> {
    if (prepared) return prepared.blob;
    const r = await fetch(upload!.url, { credentials: "include" });
    if (!r.ok) throw new Error("Re-select the photo to read it again.");
    return r.blob();
  }
  async function runReader(read: () => Promise<any>) {
    setExtracting(true);
    setError("");
    try {
      applyExtraction(await read());
    } catch (e) {
      setError(String(e));
    } finally {
      setExtracting(false);
      setOcrProgress(null);
    }
  }
  const readWithAI = () =>
    runReader(async () => {
      const form = new FormData();
      form.append("file", await imageBlob(), "screen.jpg");
      return api("/extract/ai", form);
    });
  const readLocally = () =>
    runReader(async () => {
      setOcrProgress(0);
      const { text, confidence } = await readInBrowser(
        await imageBlob(),
        setOcrProgress,
      );
      return api("/extract/text", { text: text.slice(0, 10000), confidence });
    });
  async function save(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const body = {
        ...f,
        value: Number(f.value),
        odometer: Number(f.odometer),
        temperature_c:
          f.temperature_c === "" || f.temperature_c === undefined
            ? null
            : Number(f.temperature_c),
        soc_at_measurement:
          f.soc_at_measurement === "" || f.soc_at_measurement === undefined
            ? null
            : Number(f.soc_at_measurement),
        pack: q.data?.pack,
        attachment: upload?.id || null,
      };
      const fingerprint = JSON.stringify(body);
      const pending = readLocalDraft(key + "-confirmation");
      const d =
        pending?.fingerprint === fingerprint
          ? pending
          : await api("/service-visits/" + id + "/capture-drafts", body);
      localStorage.setItem(
        key + "-confirmation",
        JSON.stringify({ id: d.id, fingerprint }),
      );
      await api("/capture-drafts/" + d.id + "/confirm", {});
      localStorage.removeItem(key);
      localStorage.removeItem(key + "-attachment");
      localStorage.removeItem(key + "-confirmation");
      await qc.invalidateQueries();
      setSuccess(true);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  if (role === "sales")
    return (
      <div className="card">
        <h1>Read-only access</h1>
        <p>A technician or manager can capture this reading.</p>
        <Link to={"/vehicles/" + vehicleId}>Back to vehicle</Link>
      </div>
    );
  if (visit.error)
    return (
      <div className="card">
        <ErrorBox error={String(visit.error)} />
        <button onClick={() => visit.refetch()}>Retry service visit</button>
      </div>
    );
  if (q.error)
    return (
      <div className="card">
        <ErrorBox error={String(q.error)} />
        <button onClick={() => q.refetch()}>Retry vehicle</button>
      </div>
    );
  if (!q.data) return <Loading />;
  return (
    <div className="capture-page">
      <Link className="back" to={"/vehicles/" + vehicleId}>
        <ArrowLeft size={15} /> Vehicle workspace
      </Link>
      <PageBanner
        label={`${isIntake ? "Acquisition intake" : "Service visit"} · ${visit.data?.ro || "Loading visit…"}`}
        title={
          isIntake ? "Record an Intake Baseline" : "Capture a Battery Reading"
        }
      >
        {isIntake
          ? "A baseline gives the Timeline a starting point. It is not dealer service history."
          : "Review the source. Confirm the reading. Build the history."}
      </PageBanner>
      {q.data && (
        <div className="capture-context">
          <Car />
          <div>
            <strong>
              {q.data.year} {q.data.make} {q.data.model}
            </strong>
            <small>
              {q.data.stock} · {q.data.miles.toLocaleString()} mi ·{" "}
              {q.data.pack} pack
            </small>
          </div>
          <Badge>{visit.data?.state}</Badge>
        </div>
      )}
      {success ? (
        <div className="card empty" role="status">
          <Check size={36} />
          <h2>
            {isIntake
              ? "Baseline added to the Timeline"
              : "Reading added to the Timeline"}
          </h2>
          <p>
            {isIntake
              ? "The baseline is now the starting point for this vehicle's evidence."
              : "The assessment has been recalculated and saved."}
          </p>
          <button
            className="primary"
            onClick={() => nav("/vehicles/" + vehicleId)}
          >
            Open updated appraisal <ArrowUpRight size={17} />
          </button>
        </div>
      ) : (
        <>
          <VinCheck expected={q.data.vin} />
          <form onSubmit={save}>
            <div
              className="capture-methods"
              role="group"
              aria-label="Input method"
            >
              <button
                type="button"
                aria-pressed={captureMethod === "manual"}
                className={captureMethod === "manual" ? "selected" : ""}
                onClick={() => setCaptureMethod("manual")}
              >
                <FileText size={19} /> Enter reading
              </button>
              <button
                type="button"
                aria-pressed={captureMethod === "photo"}
                className={captureMethod === "photo" ? "selected" : ""}
                onClick={() => setCaptureMethod("photo")}
              >
                <Upload size={19} /> Upload photo
              </button>
            </div>
            <section
              className="card"
              hidden={captureMethod !== "photo" && !upload}
            >
              <div className="step-title">
                <span>1</span>
                <h2>Capture the evidence</h2>
                <Badge>Manual review</Badge>
              </div>
              <label className="upload">
                <Upload size={25} />
                <strong>Photograph or upload a diagnostic screen</strong>
                <span>JPEG, PNG or WebP · up to 8 MB</span>
                <input
                  aria-label="Upload diagnostic image"
                  type="file"
                  disabled={busy || extracting || uploading}
                  accept="image/png,image/jpeg,image/webp"
                  capture="environment"
                  onChange={async (e) => {
                    const file = e.target.files?.[0];
                    if (!file) return;
                    setUploading(true);
                    if (prepared) URL.revokeObjectURL(prepared.url);
                    // Formats the browser cannot decode still upload; they just skip the sharpness check.
                    setPrepared(await prepareImage(file).catch(() => null));
                    const form = new FormData();
                    form.append("file", file);
                    try {
                      const uploaded = await api("/uploads", form);
                      setUpload(uploaded);
                      localStorage.setItem(
                        key + "-attachment",
                        JSON.stringify(uploaded),
                      );
                      const next = {
                        ...f,
                        measurement: "ambiguous",
                        value: "",
                      };
                      setF(next);
                      localStorage.setItem(key, JSON.stringify(next));
                    } catch (err) {
                      setError(String(err));
                    } finally {
                      setUploading(false);
                    }
                  }}
                />
              </label>
              {(uploading || extracting) && (
                <p role="status">
                  {uploading
                    ? "Storing the image…"
                    : ocrProgress !== null
                      ? `Reading in your browser… ${Math.round(ocrProgress * 100)}%`
                      : "Reading the image. Review is required before confirmation."}
                </p>
              )}
              {upload && (
                <>
                  <img
                    className="uploaded"
                    src={prepared?.url || upload.url}
                    alt="Original uploaded diagnostic evidence"
                  />
                  {prepared && (
                    <p
                      className={
                        prepared.sharp ? "sharpness ok" : "sharpness blurry"
                      }
                    >
                      {prepared.sharp
                        ? "Photo is sharp enough to read."
                        : "Photo looks blurry. Retake it closer and steadier for a reliable reading."}
                    </p>
                  )}
                  <p className="warning">{upload.message}</p>
                  {upload.flags && upload.flags.length > 1 && (
                    <ul className="review-flags">
                      {upload.flags
                        .filter((x) => x !== "Explicit confirmation required")
                        .map((x) => (
                          <li key={x}>{x}</li>
                        ))}
                    </ul>
                  )}
                  {upload.transcript && (
                    <details>
                      <summary>
                        Review extracted text
                        {upload.engine ? ` · read by ${upload.engine}` : ""}
                      </summary>
                      <pre className="ocr-transcript">{upload.transcript}</pre>
                    </details>
                  )}
                  <div className="reader-buttons">
                    {ai.data?.vision && (
                      <button
                        type="button"
                        className="primary"
                        disabled={busy || extracting || uploading}
                        onClick={readWithAI}
                      >
                        <Sparkles size={16} /> Read with AI · {ai.data.model}
                      </button>
                    )}
                    <button
                      type="button"
                      disabled={busy || extracting || uploading}
                      onClick={readLocally}
                    >
                      <ScanText size={16} /> Read in browser · Tesseract.js
                    </button>
                    {upload.extraction === "available" && (
                      <button
                        type="button"
                        disabled={busy || extracting || uploading}
                        onClick={() =>
                          runReader(() =>
                            api("/attachments/" + upload.id + "/extract", {}),
                          )
                        }
                      >
                        Extract with configured OCR
                      </button>
                    )}
                  </div>
                  <p className="muted reader-note">
                    Readers only transcribe. Built-in rules decide what counts
                    as battery health, so a charge-level screen is never
                    recorded as health.
                  </p>
                </>
              )}
              <p className="muted">
                Review the original image against the fields below before
                confirming.
              </p>
            </section>
            <section className="card">
              <div className="step-title">
                <span>{captureMethod === "photo" || upload ? "2" : "1"}</span>
                <h2>Review the reading</h2>
              </div>
              <div className="info">
                Battery health is remaining usable capacity. Charge level is how
                full the battery is right now.
              </div>
              <div className="form-grid">
                <label>
                  Measurement type
                  <select
                    value={f.measurement}
                    onChange={(e) => change("measurement", e.target.value)}
                  >
                    <option value="ambiguous">Select measurement type</option>
                    <option value="health">
                      Battery health / usable capacity
                    </option>
                    <option value="charge">State of charge</option>
                  </select>
                </label>
                <label>
                  Reading (%)
                  <input
                    required
                    type="number"
                    min="0"
                    max="100"
                    step="0.01"
                    inputMode="decimal"
                    value={f.value}
                    onChange={(e) => change("value", e.target.value)}
                  />
                </label>
                <label>
                  Reading date
                  <input
                    required
                    type="date"
                    value={f.date}
                    onChange={(e) => change("date", e.target.value)}
                  />
                </label>
                <label>
                  Odometer
                  <input
                    required
                    type="number"
                    min="0"
                    step="0.01"
                    inputMode="decimal"
                    placeholder={String(q.data?.miles || "")}
                    value={f.odometer}
                    onChange={(e) => change("odometer", e.target.value)}
                  />
                </label>
                <label>
                  Distance unit
                  <select
                    value={f.unit}
                    onChange={(e) => change("unit", e.target.value)}
                  >
                    <option value="mi">Miles (mi)</option>
                    <option value="km">Kilometers (km)</option>
                  </select>
                </label>
                <label>
                  Source
                  <select
                    value={f.source}
                    onChange={(e) => change("source", e.target.value)}
                  >
                    {[
                      "OEM diagnostic tool",
                      "OEM dashboard",
                      "Independent test",
                      "Manual transcription",
                    ].map((x) => (
                      <option key={x}>{x}</option>
                    ))}
                  </select>
                </label>
              </div>
              <label>
                Measurement method
                <select
                  value={f.method || "BMS capacity estimate"}
                  onChange={(e) => change("method", e.target.value)}
                >
                  <option>BMS capacity estimate</option>
                  <option>Measured usable energy</option>
                  <option value="unknown">Unknown, needs review</option>
                </select>
              </label>
              <label>
                Reference capacity
                <select
                  value={f.reference_basis || "Original usable capacity"}
                  onChange={(e) => change("reference_basis", e.target.value)}
                >
                  <option>Original usable capacity</option>
                  <option>Documented replacement reference</option>
                  <option value="unknown">Unknown, needs review</option>
                </select>
              </label>
              <label>
                Measurement basis
                <select
                  value={f.basis}
                  onChange={(e) => change("basis", e.target.value)}
                >
                  <option value="usable capacity">
                    Usable capacity relative to reference
                  </option>
                  <option value="unknown">Unknown, needs review</option>
                </select>
              </label>
              <details>
                <summary>Optional measurement conditions</summary>
                <div className="form-grid">
                  <label>
                    Battery temperature (°C)
                    <input
                      type="number"
                      min="-50"
                      max="100"
                      step="0.1"
                      value={f.temperature_c || ""}
                      onChange={(e) => change("temperature_c", e.target.value)}
                    />
                  </label>
                  <label>
                    State of charge at test (%)
                    <input
                      type="number"
                      min="0"
                      max="100"
                      value={f.soc_at_measurement || ""}
                      onChange={(e) =>
                        change("soc_at_measurement", e.target.value)
                      }
                    />
                  </label>
                </div>
              </details>
              <div className="notes-field">
                <VoiceButton
                  label="Dictate notes"
                  onText={(t) =>
                    change("notes", f.notes ? f.notes + " " + t : t)
                  }
                />
                <label>
                  Internal notes (optional)
                  <textarea
                    value={f.notes}
                    onChange={(e) => change("notes", e.target.value)}
                    placeholder="Measurement conditions, temperature, SOC, or source context if known"
                  />
                </label>
              </div>
              <ErrorBox error={error} />
            </section>
            <div className="confirm-bar">
              <span>Only confirmed health readings affect the assessment.</span>
              <button
                className="primary"
                disabled={busy || extracting || uploading}
              >
                {busy
                  ? "Saving and assessing…"
                  : isIntake
                    ? "Confirm baseline"
                    : "Confirm and add to Timeline"}
                <Check size={17} />
              </button>
            </div>
          </form>
        </>
      )}
    </div>
  );
}
export const REPORT_STATUS = [
  { key: "published", label: "Published", color: "#0e7a55", tone: "teal" },
  { key: "draft", label: "Draft", color: "#9aa5a0", tone: "neutral" },
  { key: "expired", label: "Expired", color: "#c58a1c", tone: "amber" },
  { key: "revoked", label: "Revoked", color: "#b42318", tone: "red" },
];
export const statusInfo = (s: string) =>
  REPORT_STATUS.find((x) => x.key === s) || REPORT_STATUS[1];
export const QUALITY_ORDER = ["strong", "moderate", "limited"];

export function downloadCsv(name: string, rows: (string | number)[][]) {
  // Prefix cells a spreadsheet would run as a formula (=, +, -, @) so text stays text.
  const cell = (c: string | number) =>
    typeof c === "number" ? String(c) : /^[=+\-@\t\r]/.test(c) ? "'" + c : c;
  const csv = rows
    .map((r) => r.map((c) => `"${cell(c).replace(/"/g, '""')}"`).join(","))
    .join("\n");
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export function Reports() {
  const session = qc.getQueryData(["session"]) as
    | { role: string; as_of: string }
    | undefined;
  const role = session?.role || "manager";
  const q = useQuery({
    queryKey: ["reports"],
    queryFn: () => api<Report[]>("/reports"),
  });
  const vq = useQuery({
    queryKey: ["vehicles"],
    queryFn: () => api<{ items: Vehicle[]; total: number }>("/vehicles"),
  });
  const [view, setView] = useState("all");
  const [text, setText] = useState("");
  const reports = q.data || [];
  const vehicles = vq.data?.items || [];
  const today = new Date(
    (session?.as_of || new Date().toISOString().slice(0, 10)) + "T12:00:00Z",
  );
  const daysLeft = (d?: string) =>
    d
      ? Math.round(
          (new Date(d + "T12:00:00Z").getTime() - today.getTime()) / 86_400_000,
        )
      : null;

  // Latest version per vehicle decides coverage; older versions stay in the register.
  const latest = new Map<string, Report>();
  for (const r of reports) {
    const cur = latest.get(r.vehicle);
    if (!cur || r.payload.version > cur.payload.version)
      latest.set(r.vehicle, r);
  }
  const live = reports.filter((r) => r.status === "published");
  const liveByVehicle = new Set(live.map((r) => r.vehicle));
  const stale = live.filter((r) => r.newer_evidence);
  const expiring = live.filter((r) => {
    const n = daysLeft(r.payload.expires_on);
    return n !== null && n <= 30;
  });
  const unreported = vehicles.filter(
    (v) => v.recommendation?.interval && !liveByVehicle.has(v.id),
  );
  const coverage = vehicles.length
    ? Math.round((liveByVehicle.size / vehicles.length) * 100)
    : 0;

  const statusData = REPORT_STATUS.map((s) => ({
    name: s.label,
    value: reports.filter((r) => r.status === s.key).length,
    color: s.color,
  })).filter((d) => d.value > 0);
  const makes = [...new Set(vehicles.map((v) => v.make))].sort();
  const coverageData = makes.map((make) => {
    const own = vehicles.filter((v) => v.make === make);
    const withReport = own.filter((v) => liveByVehicle.has(v.id)).length;
    return {
      make,
      "With live report": withReport,
      "No live report": own.length - withReport,
    };
  });
  const qualityData = QUALITY_ORDER.map((quality) => ({
    quality: quality[0].toUpperCase() + quality.slice(1),
    count: live.filter((r) => r.payload.quality === quality).length,
  }));

  const needle = text.trim().toLowerCase();
  const rows = [...reports]
    .filter((r) =>
      view === "all"
        ? true
        : view === "inactive"
          ? r.status === "expired" || r.status === "revoked"
          : r.status === view,
    )
    .filter(
      (r) =>
        !needle ||
        (r.payload.vehicle + " " + r.payload.vin)
          .toLowerCase()
          .includes(needle),
    )
    .sort(
      (x, y) =>
        y.payload.as_of.localeCompare(x.payload.as_of) ||
        y.payload.version - x.payload.version,
    );
  const count = (k: string) =>
    k === "all"
      ? reports.length
      : k === "inactive"
        ? reports.filter(
            (r) => r.status === "expired" || r.status === "revoked",
          ).length
        : reports.filter((r) => r.status === k).length;
  const views = [
    ["all", "All"],
    ["published", "Published"],
    ...(role === "manager" ? [["draft", "Drafts"]] : []),
    ["inactive", "Expired or revoked"],
  ];

  function exportCsv() {
    downloadCsv("voltvault-battery-reports.csv", [
      [
        "Vehicle",
        "VIN",
        "Version",
        "Status",
        "Health low %",
        "Health high %",
        "Evidence",
        "As of",
        "Expires",
        "Newer evidence",
      ],
      ...rows.map((r) => [
        r.payload.vehicle,
        r.payload.vin,
        r.payload.version,
        r.status,
        r.payload.interval?.[0] ?? "",
        r.payload.interval?.[1] ?? "",
        r.payload.quality,
        r.payload.as_of,
        r.payload.expires_on || "",
        r.newer_evidence ? "yes" : "no",
      ]),
    ]);
  }

  if (q.isPending) return <Loading />;
  const attention = [
    ...stale.map((r) => ({
      id: "s" + r.id,
      title: r.payload.vehicle,
      note: `Version ${r.payload.version} predates newer evidence. Publish a new version.`,
      to: "/vehicles/" + r.vehicle,
      action: "Open vehicle",
    })),
    ...expiring.map((r) => {
      const n = daysLeft(r.payload.expires_on) ?? 0;
      return {
        id: "e" + r.id,
        title: r.payload.vehicle,
        note:
          n < 0
            ? `Expired ${-n} days ago.`
            : `Link expires in ${n} day${n === 1 ? "" : "s"}.`,
        to: "/reports/" + r.id + "/preview",
        action: "Review",
      };
    }),
    ...(role === "manager" && unreported.length
      ? [
          {
            id: "unreported",
            title: `${unreported.length} appraised vehicle${unreported.length === 1 ? "" : "s"} without a published report`,
            note: `Including ${unreported
              .slice(0, 3)
              .map((v) => v.stock)
              .join(
                ", ",
              )}. Open a vehicle and choose Preview battery report to create one.`,
            to: "/vehicles?view=ready",
            action: "View vehicles",
          },
        ]
      : []),
  ];

  return (
    <div className="page">
      <PageBanner
        label="Buyer handoff"
        title="Battery Reports"
        actions={
          <button
            className="button"
            onClick={exportCsv}
            disabled={!rows.length}
          >
            <Download size={16} /> Export CSV
          </button>
        }
      >
        Immutable evidence summaries. Each published version has its own link.
      </PageBanner>

      {reports.length === 0 ? (
        <div className="empty">
          <FileText />
          <h2>No reports yet</h2>
          <p>Open a vehicle to preview its battery report.</p>
          <Link className="button" to="/vehicles">
            Browse vehicles
          </Link>
        </div>
      ) : (
        <>
          <div className="dash-kpi-row">
            <div className="dash-kpi">
              <span className="dash-kpi-num">{live.length}</span>
              <span className="dash-kpi-label">Live reports</span>
            </div>
            <div className="dash-kpi">
              <span className="dash-kpi-num">{coverage}%</span>
              <span className="dash-kpi-label">
                Inventory covered ({liveByVehicle.size} of {vehicles.length})
              </span>
            </div>
            <div className={"dash-kpi" + (stale.length ? " accent" : "")}>
              <span className="dash-kpi-num">{stale.length}</span>
              <span className="dash-kpi-label">Out of date</span>
            </div>
            <div className={"dash-kpi" + (expiring.length ? " accent" : "")}>
              <span className="dash-kpi-num">{expiring.length}</span>
              <span className="dash-kpi-label">Expiring in 30 days</span>
            </div>
            {role === "manager" && (
              <div className="dash-kpi">
                <span className="dash-kpi-num">{count("draft")}</span>
                <span className="dash-kpi-label">Drafts</span>
              </div>
            )}
          </div>

          <div className="dash-analytics">
            <div className="dash-chart-card">
              <h3>Report status</h3>
              <p className="sr-only">
                {statusData.map((b) => `${b.name}: ${b.value}`).join(", ")}
              </p>
              <div aria-hidden="true">
                <ResponsiveContainer width="100%" height={220}>
                  <PieChart accessibilityLayer={false}>
                    <Pie
                      rootTabIndex={-1}
                      data={statusData}
                      cx="50%"
                      cy="50%"
                      innerRadius={55}
                      outerRadius={85}
                      paddingAngle={2}
                      dataKey="value"
                    >
                      {statusData.map((d) => (
                        <Cell key={d.name} fill={d.color} />
                      ))}
                    </Pie>
                    <Tooltip />
                    <Legend verticalAlign="bottom" height={36} />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </div>
            <div className="dash-chart-card">
              <h3>Coverage by make</h3>
              <ResponsiveContainer width="100%" height={220}>
                <BarChart
                  data={coverageData}
                  layout="vertical"
                  margin={{ left: 10, right: 20 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis
                    type="number"
                    allowDecimals={false}
                    tick={{ fontSize: 12 }}
                  />
                  <YAxis
                    dataKey="make"
                    type="category"
                    width={80}
                    tick={{ fontSize: 12 }}
                  />
                  <Tooltip />
                  <Legend verticalAlign="bottom" height={30} />
                  <Bar
                    dataKey="With live report"
                    stackId="c"
                    fill="#0e7a55"
                    barSize={16}
                  />
                  <Bar
                    dataKey="No live report"
                    stackId="c"
                    fill="#c9d1cd"
                    radius={[0, 3, 3, 0]}
                    barSize={16}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="dash-chart-card">
              <h3>Evidence behind live reports</h3>
              <ResponsiveContainer width="100%" height={220}>
                <BarChart data={qualityData} margin={{ left: -10, right: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                  <XAxis dataKey="quality" tick={{ fontSize: 12 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar
                    dataKey="count"
                    name="Reports"
                    fill="#0e7a55"
                    radius={[3, 3, 0, 0]}
                    barSize={28}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          {attention.length > 0 && (
            <section className="card report-attention">
              <div className="section-title">
                <h2>Needs action</h2>
                <Badge tone="amber">{attention.length}</Badge>
              </div>
              <ul>
                {attention.slice(0, 6).map((a) => (
                  <li key={a.id}>
                    <div>
                      <strong>{a.title}</strong>
                      <small>{a.note}</small>
                    </div>
                    <Link className="btn-minimal" to={a.to}>
                      {a.action}
                    </Link>
                  </li>
                ))}
              </ul>
              {attention.length > 6 && (
                <p className="muted">And {attention.length - 6} more.</p>
              )}
            </section>
          )}

          <section className="card report-register">
            <div className="toolbar">
              <div className="segments">
                {views.map(([k, label]) => (
                  <button
                    key={k}
                    className={view === k ? "selected" : ""}
                    onClick={() => setView(k)}
                  >
                    {label} <span>{count(k)}</span>
                  </button>
                ))}
              </div>
              <label className="search">
                <Search size={16} />
                <input
                  aria-label="Search reports"
                  placeholder="Search vehicle or VIN"
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                />
              </label>
            </div>
            <div className="table-wrap">
              <table className="tbl">
                <thead>
                  <tr>
                    <th>Vehicle</th>
                    <th>Version</th>
                    <th>Status</th>
                    <th>Health</th>
                    <th>Evidence</th>
                    <th>As of</th>
                    <th>Expires</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) => {
                    const st = statusInfo(r.status);
                    const n = daysLeft(r.payload.expires_on);
                    return (
                      <tr key={r.id}>
                        <td>
                          <strong>{r.payload.vehicle}</strong>
                          <br />
                          <span className="body-small">
                            VIN {r.payload.vin}
                          </span>
                          {r.newer_evidence && r.status === "published" && (
                            <>
                              {" "}
                              <Badge tone="amber">Newer evidence</Badge>
                            </>
                          )}
                        </td>
                        <td>v{r.payload.version}</td>
                        <td>
                          <Badge tone={st.tone}>{st.label}</Badge>
                        </td>
                        <td>
                          {r.payload.interval
                            ? interval(r.payload.interval)
                            : "—"}
                        </td>
                        <td className="cap">{r.payload.quality}</td>
                        <td>{date(r.payload.as_of)}</td>
                        <td>
                          {r.payload.expires_on
                            ? date(r.payload.expires_on)
                            : "—"}
                          {n !== null &&
                            n >= 0 &&
                            n <= 30 &&
                            r.status === "published" && (
                              <>
                                <br />
                                <span className="body-small">in {n} days</span>
                              </>
                            )}
                        </td>
                        <td>
                          <Link
                            className="btn-minimal"
                            to={"/reports/" + r.id + "/preview"}
                          >
                            Preview
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                  {rows.length === 0 && (
                    <tr>
                      <td colSpan={8} className="muted">
                        No reports match this view.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </div>
  );
}
export function ReportBody({ p, token }: { p: Payload; token?: string }) {
  return (
    <article className="report-paper">
      <div className="report-brand">
        <BatteryCharging />
        <strong>VOLTVAULT</strong>
        <Badge>Dealer-issued evidence summary</Badge>
      </div>
      <h1>Battery Health Report</h1>
      <p>{p.vehicle}</p>
      <small>
        VIN {p.vin} · Version {p.version} · As of {date(p.as_of)}
      </small>
      {p.expires_on && (
        <small>
          Expires {date(p.expires_on)}. Scan the QR for current status.
        </small>
      )}
      <div className="report-health">
        <small>Estimated battery health</small>
        <HealthGauge interval={p.interval} explain="of reference capacity" />
        <Badge tone="teal">{p.quality} evidence</Badge>
        <p>{p.reason}</p>
        <p>
          Last recorded:{" "}
          {p.last
            ? `${p.last.value}% on ${date(p.last.date)}`
            : "No confirmed readings"}
        </p>
      </div>
      {p.life && <LifeBlock life={p.life} variant="buyer" />}
      {p.evidence_basis?.state === "baseline_only" && (
        <div className="warning">
          Acquisition baseline only. No dealer service history is recorded yet,
          and a single test cannot show a trend.
        </div>
      )}
      <h2>Current-pack history</h2>
      <p>
        Pack: {p.pack}. Earlier pack readings are excluded from this estimate.
        {p.pack_context?.start_date && (
          <>
            {" "}
            Segment start: {date(p.pack_context.start_date)} (
            {p.pack_context.verification}). Replacement coverage is assessed
            separately.
          </>
        )}
      </p>
      {p.readings.length > 0 && <Chart readings={p.readings} />}
      <div className="report-data">
        {p.readings.map((r, i) => (
          <div key={i}>
            <span>{date(r.date)}</span>
            <strong>{r.value}%</strong>
            <span>{r.source}</span>
          </div>
        ))}
      </div>
      <div className="how-title">
        <h2>Warranty information</h2>
        <How k="warranty" />
      </div>
      <p>{p.warranty}</p>
      <h2>What this report tells you</h2>
      <p>{p.limitations}</p>
      <p>
        Battery health means usable capacity relative to the relevant reference
        capacity. It is different from charge level or driving range.
      </p>
      {token && (
        <div className="qr">
          <img
            src={"/api/public/reports/" + token + "/qr"}
            alt="QR code for this exact report version"
          />
          <div>
            <strong>Keep the evidence with the vehicle</strong>
            <p>
              <a href={"/r/" + token}>Open this published version</a>
            </p>
            <a
              className="button"
              href={"/api/public/reports/" + token + "/pdf"}
            >
              Download PDF <FileText size={16} />
            </a>
          </div>
        </div>
      )}
      <div className="report-footer">
        {p.dealer}
        <br />
        Generated {date(p.generated_at)} · Independent Tek-Qubit concept
      </div>
    </article>
  );
}
export function Preview() {
  const canPublish =
    (qc.getQueryData(["session"]) as { role: string })?.role === "manager";
  const { id } = useParams();
  const q = useQuery({
    queryKey: ["reports"],
    queryFn: () => api<Report[]>("/reports"),
  });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const r = q.data?.find((r) => r.id === id);
  async function act(action: string) {
    setBusy(true);
    try {
      await api("/reports/" + id + "/" + action, {});
      await q.refetch();
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  if (!r)
    return q.isLoading ? (
      <Loading />
    ) : (
      <div className="card">
        <h2>Report unavailable</h2>
        <p>
          {q.error
            ? String(q.error)
            : "This report does not exist or is not available to your role."}
        </p>
        <Link to="/reports">Back to reports</Link>
      </div>
    );
  return (
    <div className="page">
      <Link to="/reports" className="back">
        <ArrowLeft size={15} /> Reports
      </Link>
      <div className="page-title">
        <div>
          <h1>Report preview</h1>
          <p>Review the buyer-visible snapshot before publication.</p>
        </div>
        <div className="actions">
          <Badge>{r.status}</Badge>
          {r.newer_evidence && (
            <Badge tone="amber">Newer evidence available</Badge>
          )}
          {r.status === "draft" && canPublish ? (
            <button
              className="primary"
              disabled={busy}
              onClick={() => act("publish")}
            >
              Publish report
            </button>
          ) : r.status === "published" ? (
            <>
              <Link className="button" to={"/r/" + r.token}>
                Open public report
              </Link>
              {canPublish && (
                <button disabled={busy} onClick={() => act("revoke")}>
                  Revoke
                </button>
              )}
            </>
          ) : null}
        </div>
      </div>
      <ErrorBox error={error} />
      <ReportBody
        p={r.payload}
        token={r.status === "published" ? r.token : undefined}
      />
    </div>
  );
}
export function PublicReport() {
  const { token } = useParams();
  const q = useQuery({
    queryKey: ["public", token],
    queryFn: () => api<Payload>("/public/reports/" + token),
    retry: false,
  });
  return (
    <div className="public">
      {q.error ? (
        <div className="card public-unavailable">
          <h1>Report unavailable</h1>
          <p>{friendlyError(q.error)}</p>
          <p className="muted">
            Ask the dealer for a current link to this vehicle's battery report.
          </p>
        </div>
      ) : q.data ? (
        <ReportBody p={q.data} token={token} />
      ) : (
        <Loading />
      )}
    </div>
  );
}
export function Sources() {
  const q = useQuery({ queryKey: ["sources"], queryFn: () => api("/sources") });
  return (
    <div className="page">
      <PageBanner label="Governance" title="Sources & Settings">
        Know where the evidence comes from, and where its limits are.
      </PageBanner>
      <div className="settings-grid">
        <section
          className="card real-data-card"
          aria-labelledby="real-data-title"
        >
          <h2 id="real-data-title">Real data behind the numbers</h2>
          <Badge tone="teal">Published, real-world sources</Badge>
          <p>
            The forecast, pricing and sustainability figures are built on, and
            checked against, published data from real EVs.
          </p>
          <ul className="dataset-list">
            {q.data?.datasets?.map((d: any) => (
              <li key={d.title}>
                <a
                  href={d.url}
                  target="_blank"
                  rel="noreferrer"
                  title={d.source}
                >
                  {d.title} ↗
                </a>
                <span>{d.scale}</span>
                <small>Used for: {d.use}</small>
              </li>
            ))}
          </ul>
        </section>
        <RealWorldCheck api={api} />
        {q.data?.policy && (
          <PolicyEditor
            key={q.data.policy.version}
            policy={q.data.policy}
            api={api}
          />
        )}
        {q.data?.policy && <ModelHealth api={api} />}
        {q.data?.policy && <TekionConnector api={api} />}
        <ForecastBacktest api={api} />
        <CalcMap />
        <section className="card">
          <h2>Demo dealership</h2>
          <Badge tone="amber">Synthetic inventory</Badge>
          <p>
            Northline Motors and its {q.data?.vehicle_count ?? "…"} vehicles are
            synthetic, so no real customer or VIN data is exposed. The models
            and checks above run on the real datasets. Assessment clock:{" "}
            {q.data?.as_of ? date(q.data.as_of) : "…"}. Dealer timezone:
            America/Chicago. Currency: USD.
          </p>
          <p>
            Public-data adapters run in {q.data?.mode || "…"} mode. Optional
            local Tesseract OCR proposes fields for review; manual capture
            always works.
          </p>
          <h3>Live services</h3>
          {q.data?.sources.map((s: any) => (
            <p key={s.title}>
              <a href={s.url} target="_blank" rel="noreferrer">
                {s.title} ↗
              </a>{" "}
              <small className="line-note">{s.status}</small>
            </p>
          ))}
        </section>
      </div>
    </div>
  );
}

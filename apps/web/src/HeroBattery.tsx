/**
 * Landing hero graphic: an isometric EV "skateboard" battery pack inside a wireframe car,
 * drawn as SVG (no 3D library). One weak module is amber; a scan sweeps the pack once.
 */

const U = 26; // px per model unit
const C30 = Math.cos(Math.PI / 6);

type P = [number, number, number];
const iso = ([x, y, z]: P): [number, number] => [
  (x - y) * C30 * U,
  ((x + y) * 0.5 - z) * U,
];
const pts = (ps: P[]) =>
  ps
    .map((p) =>
      iso(p)
        .map((v) => v.toFixed(1))
        .join(","),
    )
    .join(" ");

// Pack: 6 modules along the car (x) x 2 across (y), sitting in a tray.
const LEN = 12,
  WID = 5,
  MOD_L = 1.82,
  MOD_W = 2.25,
  MOD_H = 0.7,
  GAP = 0.18;
const WEAK = 8;

const modules = Array.from({ length: 12 }, (_, i) => {
  const col = i % 6,
    row = Math.floor(i / 6);
  const x0 = 0.3 + col * (MOD_L + GAP),
    y0 = 0.2 + row * (MOD_W + GAP);
  return { i, x0, y0, x1: x0 + MOD_L, y1: y0 + MOD_W, order: col + row * 0.5 };
});

// Car body side profile (x, z), drawn on the near (y = -0.4) and far (y = 5.4) sides.
const PROFILE: [number, number][] = [
  [-1.7, 0.5],
  [-1.9, 1.5],
  [0.6, 2.0],
  [3.6, 2.25],
  [5.4, 3.7],
  [9.2, 3.8],
  [11.8, 2.6],
  [13.7, 2.3],
  [13.9, 0.5],
];
// The +y side faces the viewer in this projection.
const NEAR = WID + 0.4,
  FAR = -0.4;
const FLOOR = -0.95;

function ring(cx: number, y: number, r: number) {
  return pts(
    Array.from({ length: 32 }, (_, k) => {
      const t = (k / 32) * Math.PI * 2;
      return [cx + r * Math.cos(t), y, 0.1 + r * Math.sin(t)] as P;
    }),
  );
}

/** Tyre with depth (inner face toward the car), rim and hub. */
function Wheel({ cx, y, far }: { cx: number; y: number; far?: boolean }) {
  const inner = y + (y > WID / 2 ? -0.4 : 0.4);
  return (
    <g className={"hb-wheel" + (far ? " far" : "")}>
      <polygon points={ring(cx, inner, 1.05)} className="tyre-in" />
      <polygon points={ring(cx, y, 1.05)} className="tyre" />
      <polygon points={ring(cx, y, 0.64)} className="rim" />
      <polygon points={ring(cx, y, 0.18)} className="hub" />
    </g>
  );
}

function boxFaces(
  x0: number,
  y0: number,
  x1: number,
  y1: number,
  z0: number,
  z1: number,
) {
  return {
    top: pts([
      [x0, y0, z1],
      [x1, y0, z1],
      [x1, y1, z1],
      [x0, y1, z1],
    ]),
    front: pts([
      [x1, y0, z0],
      [x1, y1, z0],
      [x1, y1, z1],
      [x1, y0, z1],
    ]),
    side: pts([
      [x0, y1, z0],
      [x1, y1, z0],
      [x1, y1, z1],
      [x0, y1, z1],
    ]),
  };
}

// View box from the extremes of everything drawn.
const extent = [
  ...PROFILE.flatMap(([x, z]) => [iso([x, NEAR, z]), iso([x, FAR, z])]),
  iso([-1.5, WID + 1.5, FLOOR]),
  iso([LEN + 1.5, -1.5, FLOOR]),
  iso([LEN + 1.5, WID + 1.5, FLOOR]),
];
const minX = Math.min(...extent.map((p) => p[0])) - 4,
  maxX = Math.max(...extent.map((p) => p[0])) + 4,
  minY = Math.min(...extent.map((p) => p[1])) - 4,
  maxY = Math.max(...extent.map((p) => p[1])) + 4;
const VB = { x: minX, y: minY, w: maxX - minX, h: maxY - minY };
const pct = (p: P) => {
  const [sx, sy] = iso(p);
  return {
    left: `${((sx - VB.x) / VB.w) * 100}%`,
    top: `${((sy - VB.y) / VB.h) * 100}%`,
  };
};

const tray = boxFaces(0, 0, LEN, WID, -0.55, 0);
const scanStart = iso([0, 0, 0]),
  scanEnd = iso([LEN, 0, 0]);

const CALLOUTS = [
  {
    at: [5.9, 1.3, MOD_H] as P,
    cls: "hb-c1",
    k: "Battery health",
    v: "Health %",
    s: "with an 80% range",
  },
  {
    at: [modules[WEAK].x0 + 0.9, modules[WEAK].y0 + 1.1, MOD_H] as P,
    cls: "hb-c2 warn",
    k: "Thin evidence",
    v: "Measure first",
    s: "",
  },
  {
    at: [11.4, 2.4, MOD_H] as P,
    cls: "hb-c3",
    k: "Fair trade-in",
    v: "Battery-adjusted",
    s: "vs a typical pack",
  },
];

export function HeroPack() {
  return (
    <figure
      className="hb"
      role="img"
      aria-label="Illustration of an EV battery pack inside a car outline, labelled with what VoltVault gives: battery health with an 80% range, a measure-first flag when evidence is thin, and a trade-in price adjusted against a typical pack."
    >
      <svg viewBox={`${VB.x} ${VB.y} ${VB.w} ${VB.h}`} aria-hidden="true">
        <defs>
          <radialGradient id="hb-glow" cx="50%" cy="56%" r="44%">
            <stop offset="0%" stopColor="#2be3a1" stopOpacity="0.28" />
            <stop offset="100%" stopColor="#2be3a1" stopOpacity="0" />
          </radialGradient>
          <linearGradient id="hb-top" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#7cf2c0" />
            <stop offset="100%" stopColor="#25b77f" />
          </linearGradient>
          <linearGradient id="hb-top-warn" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#ffd77a" />
            <stop offset="100%" stopColor="#e39a2b" />
          </linearGradient>
          <linearGradient id="hb-scan" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#bfffe6" stopOpacity="0" />
            <stop offset="60%" stopColor="#bfffe6" stopOpacity="0.55" />
            <stop offset="100%" stopColor="#ffffff" stopOpacity="0.9" />
          </linearGradient>
          <radialGradient id="hb-floor-fade" cx="50%" cy="58%" r="42%">
            <stop offset="0%" stopColor="#fff" stopOpacity="1" />
            <stop offset="100%" stopColor="#fff" stopOpacity="0" />
          </radialGradient>
          <mask id="hb-floor-mask">
            <rect
              x={VB.x}
              y={VB.y}
              width={VB.w}
              height={VB.h}
              fill="url(#hb-floor-fade)"
            />
          </mask>
          <filter id="hb-blur" x="-20%" y="-20%" width="140%" height="140%">
            <feGaussianBlur stdDeviation="14" />
          </filter>
        </defs>

        <rect
          x={VB.x}
          y={VB.y}
          width={VB.w}
          height={VB.h}
          fill="url(#hb-glow)"
        />

        {/* Floor grid */}
        <g
          mask="url(#hb-floor-mask)"
          stroke="rgba(160,255,215,0.13)"
          strokeWidth="1"
        >
          {Array.from({ length: 11 }, (_, k) => k * 1.5 - 1.5).map((x) => (
            <polyline
              key={"gx" + x}
              points={pts([
                [x, -1.5, FLOOR],
                [x, WID + 1.5, FLOOR],
              ])}
            />
          ))}
          {Array.from({ length: 6 }, (_, k) => k * 1.6 - 1.5).map((y) => (
            <polyline
              key={"gy" + y}
              points={pts([
                [-1.5, y, FLOOR],
                [LEN + 1.5, y, FLOOR],
              ])}
            />
          ))}
        </g>

        {/* Soft shadow under the car */}
        <polygon
          points={pts([
            [-1, -0.5, FLOOR],
            [LEN + 1, -0.5, FLOOR],
            [LEN + 1, WID + 0.5, FLOOR],
            [-1, WID + 0.5, FLOOR],
          ])}
          fill="#000"
          opacity="0.45"
          filter="url(#hb-blur)"
        />

        {/* Far side: body line and wheels */}
        <g className="hb-wire far">
          <polyline points={pts(PROFILE.map(([x, z]) => [x, FAR, z] as P))} />
          {PROFILE.filter((_, k) => k > 0 && k < PROFILE.length - 1).map(
            ([x, z]) => (
              <polyline
                key={"r" + x}
                points={pts([
                  [x, NEAR, z],
                  [x, FAR, z],
                ])}
              />
            ),
          )}
        </g>
        <Wheel cx={0.7} y={FAR} far />
        <Wheel cx={11.3} y={FAR} far />

        {/* Tray */}
        <polygon
          points={tray.top}
          fill="#0b231b"
          stroke="rgba(124,242,192,0.35)"
          strokeWidth="1"
        />
        <polygon points={tray.front} fill="#061712" />
        <polygon
          points={tray.side}
          fill="#081d16"
          stroke="rgba(124,242,192,0.25)"
          strokeWidth="1"
        />

        {/* Modules, back to front */}
        {[...modules]
          .sort((a, b) => a.x0 + a.y0 - (b.x0 + b.y0))
          .map((m) => {
            const f = boxFaces(m.x0, m.y0, m.x1, m.y1, 0, MOD_H);
            const warn = m.i === WEAK;
            const cells: P[] = [];
            for (let a = 0; a < 3; a++)
              for (let b = 0; b < 4; b++)
                cells.push([
                  m.x0 + 0.33 + a * 0.58,
                  m.y0 + 0.36 + b * 0.51,
                  MOD_H,
                ]);
            return (
              <g
                key={m.i}
                className={"hb-mod" + (warn ? " warn" : "")}
                style={{ animationDelay: `${0.25 + m.order * 0.11}s` }}
              >
                <polygon points={f.side} fill={warn ? "#8a5a12" : "#0f6b47"} />
                <polygon points={f.front} fill={warn ? "#b27419" : "#16895c"} />
                <polygon
                  points={f.top}
                  fill={`url(#${warn ? "hb-top-warn" : "hb-top"})`}
                />
                {cells.map((c, k) => {
                  const [cx, cy] = iso(c);
                  return (
                    <ellipse
                      key={k}
                      cx={cx}
                      cy={cy}
                      rx={U * 0.17}
                      ry={U * 0.1}
                      fill={warn ? "rgba(90,50,0,0.35)" : "rgba(4,60,38,0.35)"}
                    />
                  );
                })}
              </g>
            );
          })}

        {/* Bus bar */}
        <polyline
          points={pts([
            [0.4, WID / 2, MOD_H + 0.05],
            [LEN - 0.4, WID / 2, MOD_H + 0.05],
          ])}
          stroke="#eafff6"
          strokeOpacity="0.55"
          strokeWidth="2"
          strokeLinecap="round"
        />

        {/* One scan sweep along the pack */}
        <polygon
          className="hb-scan"
          points={pts([
            [-0.5, -0.2, -0.4],
            [0, -0.2, -0.4],
            [0, WID + 0.2, -0.4],
            [0, WID + 0.2, MOD_H + 0.6],
            [0, -0.2, MOD_H + 0.6],
            [-0.5, -0.2, MOD_H + 0.6],
          ])}
          fill="url(#hb-scan)"
          style={{
            ["--tx" as string]: `${scanEnd[0] - scanStart[0]}px`,
            ["--ty" as string]: `${scanEnd[1] - scanStart[1]}px`,
          }}
        />

        {/* Near side: wheels and body line */}
        <Wheel cx={0.7} y={NEAR} />
        <Wheel cx={11.3} y={NEAR} />
        <g className="hb-wire">
          <polyline points={pts(PROFILE.map(([x, z]) => [x, NEAR, z] as P))} />
        </g>

        {/* Leader dots */}
        {CALLOUTS.map((c) => {
          const [x, y] = iso(c.at);
          return (
            <circle
              key={c.k}
              className={"hb-dot " + c.cls}
              cx={x}
              cy={y}
              r="4"
            />
          );
        })}
      </svg>

      {CALLOUTS.map((c) => (
        <div
          key={c.k}
          className={"hb-callout " + c.cls}
          style={pct(c.at)}
          aria-hidden="true"
        >
          <span>{c.k}</span>
          <strong>{c.v}</strong>
          {c.s && <small>{c.s}</small>}
        </div>
      ))}
    </figure>
  );
}

import type React from "react";

function EVIllustration({ className = "" }: { className?: string }) {
  return (
    <svg
      className={"ev-illust " + className}
      viewBox="0 0 320 180"
      fill="none"
      aria-hidden="true"
    >
      <rect
        x="60"
        y="60"
        width="200"
        height="90"
        rx="20"
        fill="var(--forest)"
        opacity="0.12"
      />
      <rect
        x="80"
        y="50"
        width="160"
        height="80"
        rx="16"
        stroke="var(--green)"
        strokeWidth="2"
        opacity="0.3"
      />
      <rect
        x="240"
        y="72"
        width="10"
        height="24"
        rx="4"
        fill="var(--green)"
        opacity="0.3"
      />
      {[95, 90, 85, 78, 70].map((h, i) => (
        <rect
          key={i}
          x={94 + i * 26}
          y={120 - h * 0.6}
          width={16}
          height={h * 0.6}
          rx={3}
          fill={`rgba(22,163,74,${0.25 + i * 0.15})`}
          className="hero-bar"
          style={{ animationDelay: `${i * 0.1}s` }}
        />
      ))}
      <circle cx="260" cy="40" r="16" fill="var(--green-mint)" opacity="0.15" />
      <path
        d="M254 40l4-6h4l-4 6h4l-8 10 2-6h-4l4-6z"
        fill="var(--green)"
        opacity="0.6"
      />
      <circle
        cx="50"
        cy="100"
        r="24"
        fill="var(--green-paper-light)"
        opacity="0.3"
      />
      <path
        d="M42 100 l4-8h4l-2 4h4l-8 12 2-6h-4z"
        fill="var(--green)"
        opacity="0.4"
      />
    </svg>
  );
}

/** The dark header band every page opens with: label, title, one line, optional actions. */
export function PageBanner({
  label,
  title,
  children,
  actions,
}: {
  label: React.ReactNode;
  title: React.ReactNode;
  children?: React.ReactNode;
  actions?: React.ReactNode;
}) {
  return (
    <div className="dash-welcome">
      <div className="dash-welcome-text">
        <span className="kicker">{label}</span>
        <h1>{title}</h1>
        {children && <p>{children}</p>}
      </div>
      {actions && <div className="dash-welcome-actions">{actions}</div>}
      <div className="dash-welcome-visual">
        <EVIllustration />
      </div>
    </div>
  );
}

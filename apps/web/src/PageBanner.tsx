import type React from "react";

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
    </div>
  );
}

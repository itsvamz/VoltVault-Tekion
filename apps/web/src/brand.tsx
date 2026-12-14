// Brand + theme assets: SVG illustrations
// used by the landing and portal pages.

// Leaf silhouette (production vector used on green backgrounds).
export function Leaf({
  size = 26,
  className = "",
}: {
  size?: number;
  className?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="currentColor"
      className={className}
      role="img"
      aria-label="Leaf"
    >
      <path
        d="M12 2c5 0 9 4 9 9s-4 9-9 9S3 14 3 9c0-5 4-9 9-9Z"
        opacity="0.3"
      />
      <path d="M12 3.5A7.5 7.5 0 1 0 12 19a7.5 7.5 0 0 0 0-15Z" />
    </svg>
  );
}

// ----- Theme illustration SVGs -----

// Battery charging station with motion flash (EV theme).
export function GreenServer({
  size = 34,
  color = "currentColor",
}: {
  size?: number;
  color?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M12 7v7" />
      <path d="M16 9l-4 7-4-7" />
      <path d="M12 5a7 7 0 0 0 0-4" />
      <path d="M12 2v3" />
      <path d="M9 22v-3" />
      <circle cx="10" cy="12" r="2.6" />
    </svg>
  );
}

// Paper note with pencil (paperless deal jacket theme).
export function PaperNote({
  size = 34,
  color = "currentColor",
}: {
  size?: number;
  color?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <rect x="4" y="3" width="16" height="18" rx="2.5" />
      <path d="M8 8h7" />
      <path d="M8 12h6" />
      <path d="M8 16h5" />
      <path d="m18 17 2 2-6 6" />
    </svg>
  );
}

// Carbon flag (carbon tracking theme).
export function CarbonFlag({
  size = 34,
  color = "currentColor",
}: {
  size?: number;
  color?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M9 3v4l2 2-2 2V3zM5 5v10a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2v-4a2 2 0 0 0-2-2H7" />
      <path d="M4 9h8" />
      <path d="M12 9h7a2 2 0 0 1 2 2 2 2 0 0 1-2 2h-4" />
    </svg>
  );
}

// Battery with lightning (EV/EV trade-in theme).
export function BatteryFlash({
  size = 34,
  color = "currentColor",
}: {
  size?: number;
  color?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <rect x="4" y="7" width="16" height="11" rx="2.2" />
      <path d="M8 11.5 12 5l4 7" />
      <rect x="9" y="2" width="6" height="2.2" rx="1" />
      <path d="M11.5 16v1.5H13" strokeWidth="1.2" />
    </svg>
  );
}

// Winding road path (green delivery theme).
export function RouteIcon({
  size = 34,
  color = "currentColor",
}: {
  size?: number;
  color?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="2"
      strokeLinecap="round"
    >
      <path d="M3 9h14v3H3z" />
      <path d="m16 9 3 3-3 3" />
      <path d="M9 14a2 2 0 0 1-2-2 2 2 0 0 1 2-2 2 2 0 0 1 2 2" />
      <circle cx="18.5" cy="6" r="1.3" />
    </svg>
  );
}

// Interlocking parts (circular parts marketplace theme).
export function PartsIcon({
  size = 34,
  color = "currentColor",
}: {
  size?: number;
  color?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke={color}
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <circle cx="8.5" cy="11.5" r="3.2" />
      <circle cx="15.5" cy="11.5" r="3.2" />
      <path d="M8.5 14.7v5.2" />
      <path d="M15.5 8.8v5.2" />
      <path d="M11.8 11.5h4.4" />
    </svg>
  );
}

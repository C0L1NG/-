import { useId } from "react";

export function Monogram() {
  return (
    <svg
      className="monogram"
      viewBox="0 0 40 40"
      fill="none"
      aria-hidden="true"
    >
      <rect width="40" height="40" rx="13" fill="#073f38" />
      <path
        d="M6 26 17 10h6L12 26zM15 26l10-15 9 15h-6l-3.3-5.8L21 26z"
        fill="#f6da9e"
      />
      <path d="M11 29h17" stroke="#fae6bb" strokeWidth="1.3" />
    </svg>
  );
}

// Layered engraving, kept in the right-hand bleed of each balance card.
export function BalanceArt() {
  const id = useId();
  return (
    <svg
      className="balance-art"
      aria-hidden="true"
      viewBox="0 0 400 230"
      preserveAspectRatio="xMaxYMid slice"
    >
      <defs>
        <linearGradient id={id + "sun"} x2=".3" y2="1">
          <stop stopColor="#fff0c2" />
          <stop offset="1" stopColor="#ce9c56" />
        </linearGradient>
        <linearGradient id={id + "threads"}>
          <stop stopColor="#96d7ba" stopOpacity="0" />
          <stop offset=".55" stopColor="#a5e6cb" stopOpacity=".6" />
          <stop offset="1" stopColor="#f9dd98" />
        </linearGradient>
      </defs>
      {[36, 47, 64, 87, 114].map((r) => (
        <circle
          key={r}
          cx="328"
          cy="63"
          r={r}
          stroke="#ffe1a5"
          strokeOpacity=".20"
          strokeWidth=".6"
          fill="none"
        />
      ))}
      <circle cx="328" cy="63" r="23" fill={`url(#${id}sun)`} />
      <path
        d="M258 35v10m-5-5h10m95-19v6m-3-3h6"
        stroke="#ffe8b0"
        strokeWidth="1.2"
      />
      {[
        "M55 164C170 190 199 56 292 93S370 66 440 55",
        "M32 145C167 115 207 205 315 108S416 111 459 114",
        "M12 152C145 252 234 80 320 128S389 72 448 85",
      ].map((d, i) => (
        <g key={d}>
          <path d={d + "V290H0Z"} fill={["#175b50", "#10493f", "#093b36"][i]} />
          {Array.from({ length: 38 }, (_, k) => (
            <path
              key={k}
              d={d}
              fill="none"
              transform={`translate(${k * (i === 1 ? -1.9 : 1.25)} ${k * 3.15})`}
              stroke={`url(#${id}threads)`}
              strokeWidth=".77"
              opacity={(1 - k / 43) * (0.65 + 0.15 * i)}
            />
          ))}
        </g>
      ))}
    </svg>
  );
}

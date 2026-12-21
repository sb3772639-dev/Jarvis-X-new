"use client";

/**
 * JarvisCore — holographic AI core (spec §24 premium UI).
 *
 * State = REAL system state (health / overview / WS events / e-stop) —
 * yahan koi fake gauge nahi. Sirf CSS transforms + SVG (resource-aware);
 * `prefers-reduced-motion` globals.css se saari animation khauf deta hai.
 */
import { useMemo } from "react";

export type CoreState =
  | "idle"
  | "listening"
  | "thinking"
  | "executing"
  | "approval"
  | "error"
  | "offline";

const STATE_META: Record<
  CoreState,
  { label: string; hue: string; speed: number; dim: boolean }
> = {
  idle: { label: "STANDBY", hue: "#a5f3fc", speed: 1, dim: false },
  listening: { label: "LISTENING", hue: "#67e8f9", speed: 1.4, dim: false },
  thinking: { label: "THINKING", hue: "#22d3ee", speed: 1.8, dim: false },
  executing: { label: "EXECUTING", hue: "#06b6d4", speed: 2.6, dim: false },
  approval: { label: "AWAITING APPROVAL", hue: "#ffffff", speed: 0.7, dim: false },
  error: { label: "FAULT", hue: "#f87171", speed: 0.5, dim: false },
  offline: { label: "OFFLINE", hue: "#52525b", speed: 0.3, dim: true },
};

export default function JarvisCore({
  state = "idle",
  size = 190,
}: {
  state?: CoreState;
  size?: number;
}) {
  const meta = STATE_META[state] ?? STATE_META.idle;
  // Particles: deterministic positions (har render par same — jhatka nahi)
  const particles = useMemo(
    () =>
      Array.from({ length: 10 }, (_, i) => ({
        id: i,
        x: 18 + ((i * 37) % 164),
        delay: (i % 5) * 0.9,
        dur: 4 + ((i * 13) % 5),
        r: 1 + (i % 3) * 0.6,
      })),
    [],
  );

  return (
    <div
      className="jx-core relative shrink-0"
      style={{ width: size, height: size }}
      role="img"
      aria-label={`Jarvis core: ${meta.label}`}
      data-state={state}
    >
      {/* Energy field — soft halo */}
      <div
        className="jx-core-halo"
        style={{
          background: `radial-gradient(circle, ${meta.hue}22 0%, transparent 65%)`,
        }}
      />

      <svg viewBox="0 0 200 200" className="absolute inset-0 h-full w-full">
        <defs>
          <radialGradient id="jx-core-orb" cx="42%" cy="38%" r="65%">
            <stop offset="0%" stopColor="#ffffff" stopOpacity="0.95" />
            <stop offset="45%" stopColor={meta.hue} stopOpacity="0.75" />
            <stop offset="100%" stopColor={meta.hue} stopOpacity="0.05" />
          </radialGradient>
          <linearGradient id="jx-core-ring" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor={meta.hue} stopOpacity="0.9" />
            <stop offset="50%" stopColor="#ffffff" stopOpacity="0.35" />
            <stop offset="100%" stopColor={meta.hue} stopOpacity="0.15" />
          </linearGradient>
        </defs>

        {/* Outer ring — segmented, slow spin */}
        <g
          className="jx-core-spin"
          style={{ animationDuration: `${16 / meta.speed}s` }}
        >
          <circle
            cx="100"
            cy="100"
            r="92"
            fill="none"
            stroke="url(#jx-core-ring)"
            strokeWidth="1.5"
            strokeDasharray="46 14 8 14"
            opacity={meta.dim ? 0.3 : 0.85}
          />
          {/* tick marks */}
          {Array.from({ length: 24 }, (_, i) => {
            const a = (i * 15 * Math.PI) / 180;
            const inner = i % 6 === 0 ? 82 : 87;
            return (
              <line
                key={i}
                x1={100 + Math.cos(a) * inner}
                y1={100 + Math.sin(a) * inner}
                x2={100 + Math.cos(a) * 90}
                y2={100 + Math.sin(a) * 90}
                stroke={meta.hue}
                strokeWidth={i % 6 === 0 ? 1.6 : 0.7}
                opacity={meta.dim ? 0.25 : 0.55}
              />
            );
          })}
        </g>

        {/* Middle ring — reverse, dashed */}
        <g
          className="jx-core-spin-rev"
          style={{ animationDuration: `${11 / meta.speed}s` }}
        >
          <circle
            cx="100"
            cy="100"
            r="70"
            fill="none"
            stroke={meta.hue}
            strokeWidth="1"
            strokeDasharray="4 9"
            opacity={meta.dim ? 0.25 : 0.6}
          />
          <circle
            cx="100"
            cy="100"
            r="70"
            fill="none"
            stroke="#ffffff"
            strokeWidth="0.6"
            strokeDasharray="120 318"
            opacity={meta.dim ? 0.2 : 0.7}
          />
        </g>

        {/* Inner ring — fast, thin */}
        <g
          className="jx-core-spin"
          style={{ animationDuration: `${6 / meta.speed}s` }}
        >
          <circle
            cx="100"
            cy="100"
            r="52"
            fill="none"
            stroke="url(#jx-core-ring)"
            strokeWidth="2"
            strokeDasharray="18 8 3 8"
            opacity={meta.dim ? 0.3 : 0.9}
          />
        </g>

        {/* Neural net — connected nodes with flowing link */}
        <g opacity={meta.dim ? 0.25 : 0.65}>
          {[
            [70, 82],
            [128, 74],
            [138, 122],
            [76, 132],
            [100, 100],
          ].map(([x, y], i, arr) => {
            const next = arr[(i + 1) % arr.length];
            return (
              <line
                key={`l${i}`}
                x1={x}
                y1={y}
                x2={next[0]}
                y2={next[1]}
                stroke={meta.hue}
                strokeWidth="0.7"
                strokeDasharray="3 5"
                className="jx-core-flow"
                style={{ animationDuration: `${2.4 / meta.speed}s` }}
              />
            );
          })}
          {[
            [70, 82],
            [128, 74],
            [138, 122],
            [76, 132],
            [100, 100],
          ].map(([x, y], i) => (
            <circle
              key={`n${i}`}
              cx={x}
              cy={y}
              r={i === 4 ? 3 : 2}
              fill={meta.hue}
              opacity="0.9"
            />
          ))}
        </g>

        {/* Core orb */}
        <circle
          cx="100"
          cy="100"
          r="34"
          fill="url(#jx-core-orb)"
          className="jx-core-breathe"
          style={{ animationDuration: `${3.2 / meta.speed}s` }}
        />
        <circle
          cx="100"
          cy="100"
          r="34"
          fill="none"
          stroke="#ffffff"
          strokeWidth="0.8"
          opacity="0.5"
        />

        {/* Scan line (executing/thinking hi) */}
        {(state === "executing" || state === "thinking") && (
          <rect
            x="30"
            y="98"
            width="140"
            height="2"
            fill={meta.hue}
            opacity="0.75"
            className="jx-core-scan"
          />
        )}
      </svg>

      {/* Orbiting energy particles (DOM se cheap — sirf transform) */}
      <div
        className="jx-core-spin absolute inset-0"
        style={{ animationDuration: `${9 / meta.speed}s` }}
      >
        {particles.map((p) => (
          <span
            key={p.id}
            className="jx-core-particle"
            style={{
              left: `${(p.x / 200) * 100}%`,
              top: `${8 + ((p.id * 17) % 60)}%`,
              width: p.r * 2,
              height: p.r * 2,
              background: meta.hue,
              animationDuration: `${p.dur / meta.speed}s`,
              animationDelay: `${p.delay}s`,
              opacity: meta.dim ? 0.2 : 0.7,
            }}
          />
        ))}
      </div>

      {/* State label */}
      <div className="absolute inset-x-0 -bottom-1 text-center">
        <span
          className="jx-core-label"
          style={{ color: meta.hue, opacity: meta.dim ? 0.6 : 1 }}
        >
          {meta.label}
        </span>
      </div>
    </div>
  );
}

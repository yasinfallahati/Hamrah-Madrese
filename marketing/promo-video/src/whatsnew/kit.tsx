import React, { ReactNode } from "react";
import {
  AbsoluteFill,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { clamp, FONT, theme } from "./theme";

const { colors } = theme;

/** Seconds to frames. */
export const useSec = () => {
  const { fps } = useVideoConfig();
  return (seconds: number) => Math.round(seconds * fps);
};

export const BgMesh: React.FC = () => {
  const frame = useCurrentFrame();
  const d1 = Math.sin(frame / 55) * 60;
  const d2 = Math.cos(frame / 70) * 50;
  return (
    <AbsoluteFill style={{ background: `linear-gradient(160deg, ${colors.bgAlt}, ${colors.bg} 60%)` }}>
      <div
        style={{
          position: "absolute", width: 1300, height: 1300, borderRadius: "50%", top: -560, right: -320 + d1,
          filter: "blur(60px)", background: `radial-gradient(circle, ${colors.teal}40, transparent 62%)`,
        }}
      />
      <div
        style={{
          position: "absolute", width: 1000, height: 1000, borderRadius: "50%", bottom: -520, left: -280 - d2,
          filter: "blur(80px)", background: `radial-gradient(circle, ${colors.accent}1f, transparent 65%)`,
        }}
      />
      <AbsoluteFill
        style={{
          backgroundImage: `linear-gradient(${colors.line} 1px, transparent 1px), linear-gradient(90deg, ${colors.line} 1px, transparent 1px)`,
          backgroundSize: "96px 96px",
          backgroundPosition: `${frame * 0.3}px ${frame * 0.2}px`,
          opacity: 0.18,
          maskImage: "radial-gradient(ellipse at center, black 20%, transparent 75%)",
        }}
      />
    </AbsoluteFill>
  );
};

export const Grade: React.FC = () => (
  <AbsoluteFill style={{ pointerEvents: "none" }}>
    <AbsoluteFill style={{ backgroundColor: colors.teal, mixBlendMode: "soft-light", opacity: 0.16 }} />
    <AbsoluteFill
      style={{ background: "linear-gradient(180deg, rgba(0,0,0,0.12), transparent 28%, transparent 72%, rgba(0,0,0,0.22))" }}
    />
  </AbsoluteFill>
);

export const Grain: React.FC = () => {
  const frame = useCurrentFrame();
  const noise = `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='220' height='220'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='2'/%3E%3C/filter%3E%3Crect width='220' height='220' filter='url(%23n)' opacity='0.5'/%3E%3C/svg%3E")`;
  return (
    <AbsoluteFill
      style={{
        pointerEvents: "none", backgroundImage: noise, backgroundSize: "220px",
        backgroundPosition: `${(frame * 7) % 220}px ${(frame * 13) % 220}px`, opacity: 0.07, mixBlendMode: "overlay",
      }}
    />
  );
};

export const Vignette: React.FC = () => (
  <AbsoluteFill
    style={{ pointerEvents: "none", background: "radial-gradient(ellipse at center, transparent 55%, rgba(0,0,0,0.38) 100%)" }}
  />
);

/** Scene wrapper: five-layer stack plus a fast exit in the last frames. */
export const Scene: React.FC<{ dur: number; children: ReactNode; exit?: boolean }> = ({ dur, children, exit = true }) => {
  const frame = useCurrentFrame();
  const s = useSec();
  const start = dur - s(0.36);
  const p = exit ? interpolate(frame, [start, dur - 1], [0, 1], { ...clamp, easing: theme.ease.in }) : 0;
  return (
    <AbsoluteFill dir="rtl" lang="fa" style={{ fontFamily: FONT, color: colors.text }}>
      <BgMesh />
      <AbsoluteFill style={{ opacity: 1 - p, transform: `scale(${1 + p * 0.05})`, filter: `blur(${p * 10}px)` }}>
        {children}
      </AbsoluteFill>
      <Grade />
      <Grain />
      <Vignette />
    </AbsoluteFill>
  );
};

type From = "up" | "left" | "right" | "down";

/** Fade + move + scale entrance driven by a spring. */
export const Enter: React.FC<{
  at: number; // seconds
  from?: From;
  dist?: number;
  config?: keyof typeof theme.spring;
  style?: React.CSSProperties;
  children: ReactNode;
}> = ({ at, from = "up", dist = 44, config = "smooth", style, children }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const p = spring({ frame: frame - Math.round(at * fps), fps, config: theme.spring[config] });
  const off = interpolate(p, [0, 1], [dist, 0]);
  const move = { up: `0px ${off}px`, down: `0px ${-off}px`, left: `${-off}px 0px`, right: `${off}px 0px` }[from];
  return (
    <div
      style={{
        ...style,
        opacity: interpolate(p, [0, 0.6], [0, 1], clamp),
        translate: move,
        scale: String(interpolate(p, [0, 1], [0.94, 1])),
      }}
    >
      {children}
    </div>
  );
};

/** Word-by-word reveal; words listed in `hi` get the hero color. */
export const Words: React.FC<{ text: string; at: number; per?: number; hi?: string[]; style?: React.CSSProperties }> = ({
  text,
  at,
  per = 3,
  hi = [],
  style,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <div style={{ display: "flex", flexWrap: "wrap", columnGap: "0.28em", ...style }}>
      {text.split(" ").map((word, i) => {
        const p = spring({ frame: frame - Math.round(at * fps) - i * per, fps, config: theme.spring.snappy });
        const lit = hi.includes(word);
        return (
          <span
            key={i}
            style={{
              display: "inline-block",
              opacity: interpolate(p, [0, 0.5], [0, 1], clamp),
              translate: `0px ${interpolate(p, [0, 1], [34, 0])}px`,
              filter: `blur(${interpolate(p, [0, 1], [6, 0])}px)`,
              color: lit ? colors.hero : undefined,
              textShadow: lit ? `0 0 40px ${colors.hero}55` : undefined,
            }}
          >
            {word}
          </span>
        );
      })}
    </div>
  );
};

/** Small pill label above headlines. */
export const Kicker: React.FC<{ at: number; num?: string; children: ReactNode }> = ({ at, num, children }) => (
  <Enter at={at} from="right" dist={30} config="snappy">
    <div
      style={{
        display: "inline-flex", alignItems: "center", gap: 14, padding: "10px 22px 10px 12px", borderRadius: 999,
        background: colors.surface, border: `1px solid ${colors.line}`, fontSize: 28, fontWeight: 700, color: colors.dim,
      }}
    >
      {num && (
        <span
          style={{
            width: 42, height: 42, borderRadius: 999, background: colors.teal, color: "#fff", display: "grid",
            placeItems: "center", fontSize: 24, fontWeight: 800,
          }}
        >
          {num}
        </span>
      )}
      {children}
    </div>
  </Enter>
);

/** Screenshot inside a rounded card with Ken Burns. */
export const Shot: React.FC<{
  src: string;
  width: number;
  ratio: number; // height / width
  dur: number;
  zoomOut?: boolean;
  style?: React.CSSProperties;
}> = ({ src, width, ratio, dur, zoomOut = false, style }) => {
  const frame = useCurrentFrame();
  const k = interpolate(frame, [0, dur], [0, 1], { ...clamp, easing: theme.ease.inOut });
  const scale = zoomOut ? 1.07 - k * 0.07 : 1 + k * 0.06;
  return (
    <div
      style={{
        width, height: width * ratio, borderRadius: 28, overflow: "hidden", background: "#fff",
        border: "1px solid rgba(255,255,255,0.14)", boxShadow: "0 50px 100px -30px rgba(0,0,0,0.7)", ...style,
      }}
    >
      <Img
        src={staticFile(src)}
        style={{ width: "100%", height: "100%", objectFit: "cover", transform: `scale(${scale}) translateX(${k * -14}px)` }}
      />
    </div>
  );
};

export const Logo: React.FC<{ size: number }> = ({ size }) => (
  <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden>
    <rect width="32" height="32" rx="8" fill={colors.teal} />
    <path d="M16 8 4 14l12 6 12-6zM9 17v5c2 2 4.5 3 7 3s5-1 7-3v-5l-7 3.5z" fill="#fff" />
  </svg>
);

/** Padlock; `open` 0..1 lifts the shackle. */
export const Lock: React.FC<{ size: number; open: number; color: string }> = ({ size, open, color }) => (
  <svg viewBox="0 0 48 48" width={size} height={size} aria-hidden>
    <path
      d="M15 23 V16 a9 9 0 0 1 18 0 V23"
      fill="none"
      stroke="#fff"
      strokeWidth={4.5}
      strokeLinecap="round"
      style={{ transform: `translateY(${-open * 8}px)` }}
    />
    <rect x="9" y="22" width="30" height="20" rx="6" fill="#fff" />
    <circle cx="24" cy="31" r="3.4" fill={color} />
    <rect x="22.6" y="32" width="2.8" height="5" rx="1.4" fill={color} />
  </svg>
);

export const Cursor: React.FC<{ size: number }> = ({ size }) => (
  <svg viewBox="0 0 26 34" width={size} height={size * 1.3} aria-hidden style={{ overflow: "visible" }}>
    <path
      d="M2 2 L2 28 L9 21.5 L14 32 L19 29.6 L14 19.5 L23.5 19.5 Z"
      fill="#fff"
      stroke={colors.ink}
      strokeWidth={2}
      strokeLinejoin="round"
      style={{ filter: "drop-shadow(0 6px 10px rgba(0,0,0,0.45))" }}
    />
  </svg>
);

/** Idle float for elements that stay on screen. */
export const useFloat = (phase = 0, amp = 6) => {
  const frame = useCurrentFrame();
  return Math.sin(frame / 28 + phase) * amp;
};

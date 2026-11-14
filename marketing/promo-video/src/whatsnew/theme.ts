// Single source of truth for the "what's new" video.
import { loadFont } from "@remotion/fonts";
import { Easing, staticFile } from "remotion";

export const FONT = "Vazirmatn";
for (const [file, weight] of [
  ["Regular", "400"],
  ["Medium", "500"],
  ["Bold", "700"],
  ["ExtraBold", "800"],
]) {
  loadFont({ family: FONT, url: staticFile(`fonts/Vazirmatn-${file}.woff2`), weight });
}

export const theme = {
  colors: {
    bg: "#0b2230",
    bgAlt: "#123447",
    surface: "rgba(255,255,255,0.06)",
    line: "rgba(255,255,255,0.12)",
    hero: "#8fe3d8", // mint: one element per frame
    teal: "#1f9e8f",
    accent: "#f59332",
    rose: "#ff6b81",
    text: "#f2f8f7",
    dim: "#9db8c4",
    ink: "#16313f",
    paper: "#f4f9f8",
  },
  ease: {
    out: Easing.bezier(0.16, 1, 0.3, 1),
    inOut: Easing.bezier(0.83, 0, 0.17, 1),
    in: Easing.bezier(0.7, 0, 0.84, 0),
  },
  spring: {
    snappy: { damping: 14, stiffness: 160, mass: 0.6 },
    smooth: { damping: 20, stiffness: 90, mass: 1 },
    bouncy: { damping: 11, stiffness: 170, mass: 0.7 },
  },
  // Music bed is 100 BPM; scene cuts land on beats.
  beatSeconds: 0.6,
} as const;

export const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;

const FA = "۰۱۲۳۴۵۶۷۸۹";
export const fa = (value: string | number) => String(value).replace(/\d/g, (d) => FA[Number(d)]);

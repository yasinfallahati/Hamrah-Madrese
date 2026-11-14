// A release video built from one CHANGELOG.md section (see scripts/release-props.mjs).
import React from "react";
import {
  AbsoluteFill,
  Audio,
  CalculateMetadataFunction,
  interpolate,
  Sequence,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Kicker, Logo, Scene, useFloat } from "./kit";
import { Headline, Outro, Sub } from "./scenes";
import { clamp, fa, theme } from "./theme";

const { colors } = theme;

export type ReleaseItem = { title: string; text: string };
export type ReleaseProps = {
  version: string;
  date: string;
  summary: string;
  items: ReleaseItem[];
  phone: string;
  trialDays: string;
  domain: string;
};

// Scene lengths in music beats (0.6 s each).
const INTRO_BEATS = 8;
const ITEM_BEATS = 9;
const OUTRO_BEATS = 11;

export const releaseBeats = (items: number) => INTRO_BEATS + items * ITEM_BEATS + OUTRO_BEATS;

export const calculateReleaseMetadata: CalculateMetadataFunction<ReleaseProps> = ({ props }) => ({
  durationInFrames: Math.round(releaseBeats(props.items.length) * theme.beatSeconds * 30),
});

/* ---------------------------------------------------------------- glyphs */
type GlyphKind = "sms" | "report" | "version" | "video" | "lock" | "file" | "bell" | "spark";

const KEYWORDS: [GlyphKind, string[]][] = [
  ["video", ["ویدیو"]],
  ["version", ["نسخه"]],
  ["report", ["گزارش", "نمودار", "آمار"]],
  ["sms", ["پیامک", "اطلاع"]],
  ["lock", ["دسترسی", "اجازه", "امنیت"]],
  ["file", ["پرونده", "کارنامه", "سوابق"]],
  ["bell", ["زنگ", "برنامه", "غیبت"]],
];

const glyphFor = (title: string): GlyphKind =>
  KEYWORDS.find(([, words]) => words.some((word) => title.includes(word)))?.[0] ?? "spark";

const Glyph: React.FC<{ kind: GlyphKind; size: number }> = ({ kind, size }) => {
  const stroke = { fill: "none", stroke: "#fff", strokeWidth: 3.2, strokeLinecap: "round", strokeLinejoin: "round" } as const;
  const shapes: Record<GlyphKind, React.ReactNode> = {
    sms: (
      <>
        <path d="M10 14h44a4 4 0 0 1 4 4v24a4 4 0 0 1-4 4H28l-10 9v-9h-8a4 4 0 0 1-4-4V18a4 4 0 0 1 4-4z" {...stroke} />
        <path d="M18 26h28M18 34h18" {...stroke} />
      </>
    ),
    report: (
      <>
        <path d="M10 54h44" {...stroke} />
        <rect x="14" y="34" width="8" height="16" rx="2" {...stroke} />
        <rect x="28" y="22" width="8" height="28" rx="2" {...stroke} />
        <rect x="42" y="12" width="8" height="38" rx="2" {...stroke} />
      </>
    ),
    version: (
      <>
        <path d="M34 8h18a4 4 0 0 1 4 4v18L30 56 8 34z" {...stroke} />
        <circle cx="44" cy="20" r="4" {...stroke} />
      </>
    ),
    video: (
      <>
        <rect x="8" y="14" width="48" height="36" rx="6" {...stroke} />
        <path d="M28 24v16l13-8z" fill="#fff" />
      </>
    ),
    lock: (
      <>
        <rect x="14" y="28" width="36" height="26" rx="6" {...stroke} />
        <path d="M22 28v-7a10 10 0 0 1 20 0" {...stroke} />
        <circle cx="32" cy="41" r="3.5" fill="#fff" />
      </>
    ),
    file: (
      <>
        <path d="M16 8h22l12 12v34a2 2 0 0 1-2 2H16a2 2 0 0 1-2-2V10a2 2 0 0 1 2-2z" {...stroke} />
        <path d="M38 8v12h12M22 32h20M22 41h20" {...stroke} />
      </>
    ),
    bell: (
      <>
        <path d="M18 44V30a14 14 0 0 1 28 0v14l4 4H14z" {...stroke} />
        <path d="M27 52a5 5 0 0 0 10 0" {...stroke} />
      </>
    ),
    spark: (
      <path d="M32 8l5 17 17 5-17 5-5 17-5-17-17-5 17-5z" {...stroke} />
    ),
  };
  return (
    <svg viewBox="0 0 64 64" width={size} height={size} aria-hidden>
      {shapes[kind]}
    </svg>
  );
};

/* ----------------------------------------------------------------- intro */
const persianDate = (iso: string) => {
  const day = new Date(`${iso}T12:00:00`);
  if (Number.isNaN(day.getTime())) return "";
  return new Intl.DateTimeFormat("fa-IR-u-ca-persian", { year: "numeric", month: "long", day: "numeric" }).format(day);
};

const Intro: React.FC<{ dur: number; version: string; date: string; summary: string }> = ({ dur, version, date, summary }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const pop = spring({ frame: frame - 2, fps, config: theme.spring.bouncy });
  const breathe = 1 + Math.sin(frame / 22) * 0.015;
  const when = persianDate(date);
  return (
    <Scene dur={dur}>
      {[0, 1, 2].map((i) => {
        const p = interpolate(frame, [i * 5, i * 5 + 48], [0, 1], { ...clamp, easing: theme.ease.out });
        return (
          <div
            key={i}
            style={{
              position: "absolute", left: 960, top: 330, width: 200 + p * 900, height: 200 + p * 900, translate: "-50% -50%",
              borderRadius: "50%", border: `2px solid ${colors.line}`, opacity: 1 - p,
            }}
          />
        );
      })}
      <div
        style={{
          position: "absolute", left: 960, top: 330, translate: "-50% -50%", scale: String(pop * breathe),
          filter: `drop-shadow(0 0 50px ${colors.teal}88)`,
        }}
      >
        <Logo size={160} />
      </div>
      <div style={{ position: "absolute", top: 460, left: 160, right: 160, display: "flex", flexDirection: "column", alignItems: "center", gap: 24 }}>
        <Kicker at={0.4}>{when ? `نسخهٔ تازهٔ همیار مدرسه · ${when}` : "نسخهٔ تازهٔ همیار مدرسه"}</Kicker>
        <Headline text={`نسخهٔ ${fa(version)}`} at={0.6} hi={[fa(version)]} size={124} style={{ justifyContent: "center" }} />
        {summary && (
          <Sub at={1.3} style={{ textAlign: "center", maxWidth: 1300, fontSize: 36 }}>
            {summary}
          </Sub>
        )}
      </div>
    </Scene>
  );
};

/* ------------------------------------------------------------------ item */
const ItemScene: React.FC<{ dur: number; item: ReleaseItem; index: number; total: number }> = ({ dur, item, index, total }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const mirrored = index % 2 === 1; // alternate the side of the visual
  const tile = spring({ frame: frame - 6, fps, config: theme.spring.bouncy });
  const float = useFloat(index, 8);
  const spin = frame * 0.35;
  const words = item.title.split(" ");
  const visualLeft = mirrored ? 1060 : 140;
  const textSide = mirrored ? { left: 140 } : { right: 140 };

  return (
    <Scene dur={dur}>
      {/* big faint number */}
      <div
        style={{
          position: "absolute", top: 40, [mirrored ? "left" : "right"]: 120, fontSize: 250, fontWeight: 800, lineHeight: 1,
          color: "transparent", WebkitTextStroke: `2px ${colors.line}`,
          opacity: interpolate(frame, [0, 20], [0, 1], { ...clamp, easing: theme.ease.out }),
          translate: `0px ${interpolate(frame, [0, 30], [40, 0], { ...clamp, easing: theme.ease.out })}px`,
        }}
      >
        {fa(String(index + 1).padStart(2, "0"))}
      </div>

      {/* visual: stacked cards, glyph tile and orbit */}
      <div style={{ position: "absolute", left: visualLeft, top: 250, width: 720, height: 580 }}>
        {[2, 1].map((layer) => {
          const p = spring({ frame: frame - layer * 4, fps, config: theme.spring.smooth });
          return (
            <div
              key={layer}
              style={{
                position: "absolute", left: 160 + layer * 40, top: 70 + layer * 22, width: 400, height: 440, borderRadius: 48,
                background: colors.surface, border: `1px solid ${colors.line}`,
                opacity: interpolate(p, [0, 0.6], [0, 1], clamp) * (1 - layer * 0.25),
                rotate: `${(mirrored ? -1 : 1) * layer * 6 * p}deg`,
                translate: `0px ${float * (layer * 0.3)}px`,
              }}
            />
          );
        })}
        <div
          style={{
            position: "absolute", left: 360, top: 290, width: 520, height: 520, translate: "-50% -50%",
            borderRadius: "50%", border: `2px dashed ${colors.line}`, rotate: `${spin}deg`,
            opacity: interpolate(tile, [0, 1], [0, 1], clamp),
          }}
        >
          <div style={{ position: "absolute", top: -9, left: "50%", width: 18, height: 18, borderRadius: 99, background: colors.accent }} />
        </div>
        <div
          style={{
            position: "absolute", left: 360, top: 290, translate: `-50% calc(-50% + ${float}px)`, width: 300, height: 300,
            borderRadius: 80, display: "grid", placeItems: "center",
            background: `linear-gradient(145deg, ${colors.teal}, #146b65)`,
            boxShadow: `0 40px 90px -30px rgba(0,0,0,0.75), inset 0 1px 0 rgba(255,255,255,0.25)`,
            scale: String(tile), rotate: `${interpolate(tile, [0, 1], [mirrored ? 18 : -18, 0])}deg`,
          }}
        >
          <Glyph kind={glyphFor(item.title)} size={170} />
        </div>
      </div>

      {/* text */}
      <div style={{ position: "absolute", top: 330, width: 760, display: "flex", flexDirection: "column", gap: 28, ...textSide }}>
        <Kicker at={0.15} num={fa(index + 1)}>{`قابلیت ${fa(index + 1)} از ${fa(total)}`}</Kicker>
        <Headline text={item.title} at={0.35} hi={words.length > 1 ? [words[words.length - 1]] : []} size={item.title.length > 24 ? 74 : 88} />
        {item.text && <Sub at={1}>{item.text}</Sub>}
      </div>
    </Scene>
  );
};

/* ----------------------------------------------------------------- video */
export const HamyarRelease: React.FC<ReleaseProps> = ({ version, date, summary, items, phone, trialDays, domain }) => {
  const { fps } = useVideoConfig();
  const beat = Math.round(theme.beatSeconds * fps);
  const intro = INTRO_BEATS * beat;
  const each = ITEM_BEATS * beat;
  const outroAt = intro + items.length * each;
  const cuts = [intro, ...items.map((_, i) => intro + (i + 1) * each)];
  const sfx = (at: number, src: string, volume: number, key: string) => (
    <Sequence key={key} from={Math.max(0, at)} durationInFrames={Math.round(1.5 * fps)}>
      <Audio src={staticFile(`sfx/${src}.wav`)} volume={volume} />
    </Sequence>
  );
  return (
    <AbsoluteFill style={{ background: theme.colors.bg }}>
      <Audio src={staticFile("sfx/music.wav")} volume={0.3} />
      <Sequence durationInFrames={intro}>
        <Intro dur={intro} version={version} date={date} summary={summary} />
      </Sequence>
      {items.map((item, i) => (
        <Sequence key={i} from={intro + i * each} durationInFrames={each}>
          <ItemScene dur={each} item={item} index={i} total={items.length} />
        </Sequence>
      ))}
      <Sequence from={outroAt} durationInFrames={OUTRO_BEATS * beat}>
        <Outro dur={OUTRO_BEATS * beat} phone={phone} trialDays={trialDays} domain={domain} tagline={`نسخهٔ ${fa(version)} · همین حالا در پنل مدرسهٔ شما`} />
      </Sequence>
      {sfx(0, "hit", 0.8, "intro-hit")}
      {sfx(10, "pop", 0.35, "intro-pop")}
      {cuts.map((cut, i) => sfx(cut - Math.round(0.25 * fps), "whoosh", 0.55, `cut-${i}`))}
      {items.map((_, i) => sfx(intro + i * each + 4, "pop", 0.45, `tile-${i}`))}
      {sfx(outroAt + Math.round(1.25 * fps), "chime", 0.4, "outro-chime")}
    </AbsoluteFill>
  );
};

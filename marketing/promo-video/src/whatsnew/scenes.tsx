import React from "react";
import { interpolate, spring, useCurrentFrame, useVideoConfig } from "remotion";
import { Cursor, Enter, Kicker, Lock, Logo, Scene, Shot, useFloat, useSec, Words } from "./kit";
import { clamp, fa, theme } from "./theme";

const { colors } = theme;
const Z = "‌"; // zero-width non-joiner for Persian compound words

const FEATURES = [
  `دسترسی زنگ${Z}به${Z}زنگ دبیر`,
  `گزارش روزانهٔ مدیر`,
  `پروندهٔ دانش${Z}آموز`,
];

const Headline: React.FC<{ text: string; at: number; hi: string[]; size?: number; style?: React.CSSProperties }> = ({
  text,
  at,
  hi,
  size = 88,
  style,
}) => (
  <Words
    text={text}
    at={at}
    hi={hi}
    style={{ fontSize: size, fontWeight: 800, lineHeight: 1.2, letterSpacing: "-0.01em", ...style }}
  />
);

const Sub: React.FC<{ at: number; children: React.ReactNode; style?: React.CSSProperties }> = ({ at, children, style }) => (
  <Enter at={at} dist={28} style={{ fontSize: 34, lineHeight: 1.65, color: colors.dim, fontWeight: 500, ...style }}>
    {children}
  </Enter>
);

/* ------------------------------------------------------------------ 1. Hook */
export { Headline, Sub };

export const Hook: React.FC<{ dur: number }> = ({ dur }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = useSec();
  const pop = spring({ frame: frame - 2, fps, config: theme.spring.bouncy });
  const rot = interpolate(spring({ frame, fps, config: theme.spring.smooth }), [0, 1], [-90, 0]);
  const breathe = 1 + Math.sin(frame / 22) * 0.015;
  return (
    <Scene dur={dur}>
      {/* expanding rings: motion in the first frames */}
      {[0, 1, 2].map((i) => {
        const p = interpolate(frame, [i * 5, i * 5 + s(1.6)], [0, 1], { ...clamp, easing: theme.ease.out });
        return (
          <div
            key={i}
            style={{
              position: "absolute", left: 960, top: 360, width: 200 + p * 900, height: 200 + p * 900,
              translate: "-50% -50%", borderRadius: "50%", border: `2px solid ${colors.line}`, opacity: 1 - p,
            }}
          />
        );
      })}
      <div
        style={{
          position: "absolute", left: 960, top: 360, translate: "-50% -50%",
          scale: String(pop * breathe), rotate: `${rot}deg`, filter: `drop-shadow(0 0 50px ${colors.teal}88)`,
        }}
      >
        <Logo size={170} />
      </div>
      <div style={{ position: "absolute", top: 500, left: 0, right: 0, display: "flex", flexDirection: "column", alignItems: "center", gap: 26 }}>
        <Kicker at={0.45}>به{Z}روزرسانی تازهٔ همیار مدرسه</Kicker>
        <Headline text="مدرسه، یک قدم جلوتر" at={0.65} hi={["جلوتر"]} size={128} style={{ justifyContent: "center" }} />
        <div style={{ display: "flex", gap: 22, marginTop: 30 }}>
          {FEATURES.map((label, i) => (
            <Enter key={label} at={1.8 + i * 0.17} config="snappy" dist={30}>
              <div
                style={{
                  display: "flex", alignItems: "center", gap: 14, padding: "16px 28px 16px 18px", borderRadius: 20,
                  background: colors.surface, border: `1px solid ${colors.line}`, fontSize: 32, fontWeight: 700,
                }}
              >
                <span
                  style={{
                    width: 44, height: 44, borderRadius: 12, background: colors.teal, display: "grid", placeItems: "center",
                    fontSize: 26, fontWeight: 800,
                  }}
                >
                  {fa(i + 1)}
                </span>
                {label}
              </div>
            </Enter>
          ))}
        </div>
      </div>
    </Scene>
  );
};

/* -------------------------------------------------------- 2. Teacher access */
export const Access: React.FC<{ dur: number }> = ({ dur }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = useSec();
  const tReq = s(5);
  const tCursor = s(6.3);
  const tClick = s(7.45);
  const tOpen = s(7.65);
  const tRing = s(8);

  const back = interpolate(frame, [tReq, tReq + s(0.7)], [0, 1], { ...clamp, easing: theme.ease.inOut });
  const lockPop = spring({ frame: frame - s(2.2), fps, config: theme.spring.bouncy });
  const open = spring({ frame: frame - tOpen, fps, config: theme.spring.snappy });
  const shake = frame > s(2.6) && frame < s(3.3) ? Math.sin((frame - s(2.6)) * 1.9) * 7 * (1 - (frame - s(2.6)) / s(0.7)) : 0;

  // cursor path: from bottom-right of the card to the approve button
  const cm = interpolate(frame, [tCursor, tClick - s(0.15)], [0, 1], { ...clamp, easing: theme.ease.inOut });
  const cx = interpolate(cm, [0, 1], [880, 236]);
  const cy = interpolate(cm, [0, 1], [1010, 740]) - Math.sin(cm * Math.PI) * 60;
  const press = frame >= tClick && frame < tClick + s(0.2) ? 0.85 : 1;
  const ripple = interpolate(frame, [tClick, tClick + s(0.5)], [0, 1], { ...clamp, easing: theme.ease.out });
  const cursorIn = interpolate(frame, [tCursor, tCursor + s(0.25)], [0, 1], clamp);
  const cursorOut = interpolate(frame, [tOpen + s(0.6), tOpen + s(0.9)], [1, 0], clamp);

  const ring = spring({ frame: frame - tRing, fps, config: theme.spring.smooth });
  const drain = interpolate(frame, [tRing + s(0.6), dur], [0, 0.1], clamp);
  const R = 74;
  const C = 2 * Math.PI * R;
  const float = useFloat(0, 5);
  const lockColor = open > 0.5 ? colors.teal : colors.rose;

  return (
    <Scene dur={dur}>
      {/* text column */}
      <div style={{ position: "absolute", right: 120, top: 210, width: 690, display: "flex", flexDirection: "column", gap: 28 }}>
        <Kicker at={0.1} num={fa(1)}>دسترسی دبیر</Kicker>
        <Headline text={`هر دبیر، فقط در زنگِ خودش`} at={0.3} hi={["زنگِ", "خودش"]} />
        <Sub at={1.1}>
          دبیر فقط وقتی با کلاس زنگ دارد، برگهٔ حضور و غیاب و نمره را می{Z}بیند. بیرون از زنگ؟ از معاون اجازه می{Z}گیرد.
        </Sub>
        <div
          style={{
            display: "flex", alignItems: "center", gap: 28, marginTop: 10, opacity: interpolate(ring, [0, 0.6], [0, 1], clamp),
            translate: `0px ${interpolate(ring, [0, 1], [30, 0]) + float}px`, scale: String(interpolate(ring, [0, 1], [0.9, 1])),
          }}
        >
          <svg width={180} height={180} viewBox="0 0 180 180">
            <circle cx={90} cy={90} r={R} fill="none" stroke={colors.line} strokeWidth={12} />
            <circle
              cx={90} cy={90} r={R} fill="none" stroke={colors.teal} strokeWidth={12} strokeLinecap="round"
              strokeDasharray={C} strokeDashoffset={C * (1 - ring * (1 - drain))} transform="rotate(-90 90 90)"
            />
            <text x={90} y={90} textAnchor="middle" fontSize={50} fontWeight={800} fill="#fff" fontFamily="Vazirmatn">
              {fa(60)}
            </text>
            <text x={90} y={126} textAnchor="middle" fontSize={22} fill={colors.dim} fontFamily="Vazirmatn">
              دقیقه
            </text>
          </svg>
          <div style={{ fontSize: 34, fontWeight: 700, lineHeight: 1.5 }}>
            با تأیید معاون،
            <br />
            <span style={{ color: colors.dim, fontWeight: 500 }}>یک ساعت دسترسی</span>
          </div>
        </div>
      </div>

      {/* blocked sheet */}
      <Enter at={0.45} from="left" dist={80} style={{ position: "absolute", left: 100, top: 210 }}>
        <div
          style={{
            translate: `0px ${-back * 50}px`, scale: String(1 - back * 0.08), opacity: 1 - back * 0.45,
            filter: `blur(${back * 2}px)`, transformOrigin: "top left",
          }}
        >
          <Shot src="new/blocked.png" width={980} ratio={1260 / 2004} dur={dur} />
        </div>
      </Enter>

      {/* lock badge */}
      <div
        style={{
          position: "absolute", left: 50, top: 160, width: 130, height: 130, borderRadius: 40, display: "grid",
          placeItems: "center", background: lockColor, scale: String(lockPop), translate: `${shake}px ${float * 0.6}px`,
          boxShadow: "0 24px 50px -12px rgba(0,0,0,0.6)",
        }}
      >
        <Lock size={82} open={open} color={lockColor} />
      </div>

      {/* request card for the deputy */}
      <Enter at={5.1} from="up" dist={90} style={{ position: "absolute", left: 100, top: 560 }}>
        <div style={{ position: "relative" }}>
          <div
            style={{
              position: "absolute", top: -70, right: 0, fontSize: 26, fontWeight: 700, color: colors.text,
              display: "flex", alignItems: "center", gap: 12, padding: "10px 22px", borderRadius: 999,
              background: "rgba(11,34,48,0.94)", border: `1px solid ${colors.line}`,
            }}
          >
            <span style={{ width: 12, height: 12, borderRadius: 99, background: colors.accent }} />
            درخواست به پنل معاون رسید
          </div>
          <Shot src="new/access.png" width={980} ratio={520 / 2004} dur={dur} zoomOut />
          {/* click ripple on the approve button */}
          <div
            style={{
              position: "absolute", left: 136 - 60 * ripple, top: 187 - 60 * ripple, width: 120 * ripple, height: 120 * ripple,
              borderRadius: "50%", border: `4px solid ${colors.teal}`, opacity: frame >= tClick ? 1 - ripple : 0,
            }}
          />
        </div>
      </Enter>

      <div
        style={{
          position: "absolute", left: cx, top: cy, opacity: cursorIn * cursorOut, scale: String(press),
          transformOrigin: "top left",
        }}
      >
        <Cursor size={44} />
      </div>
    </Scene>
  );
};

/* ------------------------------------------------------- 3. Principal report */
const REPORT_LINES = [
  "گزارش مدرسهٔ دموی همیار",
  "سه‌شنبه ۲۰ آبان ۱۴۰۵",
  "حضور ۹۴٪، غایب ۱۸، تأخیر ۷",
  "خروج ۳، یادداشت انضباطی ۲",
  "بیشترین غیبت: هشتم ب (۶)",
  "همیار مدرسه",
];

const Clock: React.FC<{ minutes: number; pulse: number }> = ({ minutes, pulse }) => {
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  const mAngle = m * 6;
  const hAngle = ((h % 12) + m / 60) * 30;
  return (
    <svg width={440} height={440} viewBox="0 0 440 440" style={{ overflow: "visible" }}>
      <circle cx={220} cy={220} r={200 + pulse * 40} fill="none" stroke={colors.teal} strokeWidth={4} opacity={pulse ? 1 - pulse : 0} />
      <circle cx={220} cy={220} r={200} fill={colors.bgAlt} stroke={colors.line} strokeWidth={3} />
      {Array.from({ length: 12 }).map((_, i) => (
        <rect
          key={i} x={216} y={36} width={8} height={i % 3 === 0 ? 34 : 18} rx={4}
          fill={i % 3 === 0 ? "#fff" : colors.dim} transform={`rotate(${i * 30} 220 220)`}
        />
      ))}
      <rect x={213} y={108} width={14} height={120} rx={7} fill="#fff" transform={`rotate(${hAngle} 220 220)`} />
      <rect x={216} y={62} width={8} height={166} rx={4} fill={colors.teal} transform={`rotate(${mAngle} 220 220)`} />
      <circle cx={220} cy={220} r={14} fill="#fff" />
    </svg>
  );
};

export const Report: React.FC<{ dur: number }> = ({ dur }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = useSec();
  const tHit = s(3.6);
  const tPhone = s(4.1);
  const tSms = s(4.95);

  const clockIn = spring({ frame: frame - s(0.3), fps, config: theme.spring.smooth });
  const minutes = interpolate(frame, [s(0.5), tHit], [12 * 60 + 15, 13 * 60], { ...clamp, easing: theme.ease.inOut });
  const pulse = interpolate(frame, [tHit, tHit + s(0.7)], [0, 1], { ...clamp, easing: theme.ease.out });
  const move = interpolate(frame, [tPhone - s(0.2), tPhone + s(0.6)], [0, 1], { ...clamp, easing: theme.ease.inOut });
  const phone = spring({ frame: frame - tPhone, fps, config: theme.spring.smooth });
  const banner = spring({ frame: frame - tSms, fps, config: theme.spring.snappy });
  const float = useFloat(1, 6);
  const shownMin = Math.round(minutes);
  const digital = `${fa(Math.floor(shownMin / 60))}:${fa(String(shownMin % 60).padStart(2, "0"))}`;

  return (
    <Scene dur={dur}>
      <div style={{ position: "absolute", right: 120, top: 140, width: 700, display: "flex", flexDirection: "column", gap: 26 }}>
        <Kicker at={0.1} num={fa(2)}>گزارش مدیر</Kicker>
        <Headline text={`ساعت ۱۳:۰۰، گزارش روز روی گوشی مدیر`} at={0.3} hi={["۱۳:۰۰،"]} />
        <Sub at={1.2}>حضور، غیبت، تأخیر، خروج و یادداشت{Z}های انضباطی؛ هر روز، خودکار و کوتاه.</Sub>
        <Enter at={8.4} dist={30} style={{ marginTop: 14 }}>
          <div style={{ fontSize: 26, color: colors.dim, fontWeight: 700, marginBottom: 14 }}>فعال{Z}سازی با یک تیک در پنل پیامک</div>
          <Shot src="new/report.png" width={700} ratio={470 / 2004} dur={dur} />
        </Enter>
      </div>

      {/* clock: big at first, then moves aside for the phone */}
      <div
        style={{
          position: "absolute", left: interpolate(move, [0, 1], [320, 60]), top: interpolate(move, [0, 1], [230, 170]),
          scale: String(interpolate(clockIn, [0, 1], [0.8, 1]) * interpolate(move, [0, 1], [1, 0.62])),
          transformOrigin: "top left", opacity: interpolate(clockIn, [0, 0.5], [0, 1], clamp), translate: `0px ${float * move}px`,
        }}
      >
        <Clock minutes={minutes} pulse={pulse} />
        <div style={{ textAlign: "center", fontSize: 64, fontWeight: 800, marginTop: 20, fontVariantNumeric: "tabular-nums", direction: "ltr" }}>
          {digital}
        </div>
      </div>

      {/* phone */}
      <div
        style={{
          position: "absolute", left: 420, top: 190, width: 400, height: 700, borderRadius: 60, background: "#0a1820",
          padding: 14, boxShadow: "0 60px 120px -30px rgba(0,0,0,0.8)", border: "2px solid rgba(255,255,255,0.12)",
          opacity: interpolate(phone, [0, 0.5], [0, 1], clamp), translate: `0px ${interpolate(phone, [0, 1], [260, 0]) - float * 0.5}px`,
          rotate: `${interpolate(phone, [0, 1], [6, -2])}deg`,
        }}
      >
        <div style={{ width: "100%", height: "100%", borderRadius: 48, background: colors.paper, overflow: "hidden", position: "relative", color: colors.ink }}>
          <div style={{ display: "flex", justifyContent: "space-between", padding: "22px 34px 0", fontSize: 20, fontWeight: 700, direction: "ltr" }}>
            <span>{fa("13:00")}</span>
            <span style={{ width: 90, height: 26, borderRadius: 99, background: "#0a1820" }} />
            <span>{fa("85")}٪</span>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 12, padding: "26px 24px 18px", borderBottom: "1px solid #dde9e7" }}>
            <Logo size={50} />
            <div>
              <div style={{ fontSize: 24, fontWeight: 800 }}>همیار مدرسه</div>
              <div style={{ fontSize: 17, color: "#6b8591" }}>پیامک</div>
            </div>
          </div>
          {/* message bubble */}
          <div
            style={{
              margin: "26px 20px", padding: "20px 22px", borderRadius: 26, borderTopRightRadius: 8, background: "#fff",
              boxShadow: "0 10px 30px -12px rgba(22,49,63,0.35)", opacity: interpolate(banner, [0, 0.6], [0, 1], clamp),
              translate: `0px ${interpolate(banner, [0, 1], [40, 0])}px`, scale: String(interpolate(banner, [0, 1], [0.92, 1])),
              transformOrigin: "top right",
            }}
          >
            {REPORT_LINES.map((line, i) => {
              const p = spring({ frame: frame - tSms - s(0.35) - i * s(0.22), fps, config: theme.spring.snappy });
              return (
                <div
                  key={line}
                  style={{
                    fontSize: i === 0 ? 25 : 23, fontWeight: i === 0 || i === 2 ? 800 : 500, lineHeight: 1.75,
                    color: i === REPORT_LINES.length - 1 ? colors.teal : colors.ink,
                    opacity: interpolate(p, [0, 0.6], [0, 1], clamp), translate: `${interpolate(p, [0, 1], [-24, 0])}px 0px`,
                  }}
                >
                  {line}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </Scene>
  );
};

/* ---------------------------------------------------------- 4. Student file */
const CHIPS = [
  { label: `غیبت زنگ${Z}به${Z}زنگ`, note: "با ساعت ثبت و نام دبیر", color: "#ff6b81", side: "right", top: 420 },
  { label: "تأخیر", note: "ثبت در همان زنگ", color: "#f59332", side: "left", top: 470 },
  { label: "خروج از مدرسه", note: "ساعت و علت خروج", color: "#1f9e8f", side: "right", top: 640 },
  { label: "یادداشت انضباطی", note: "بایگانی برای همیشه", color: "#ffffff", side: "left", top: 690 },
] as const;

export const StudentFile: React.FC<{ dur: number }> = ({ dur }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = useSec();
  const box = spring({ frame: frame - s(5.2), fps, config: theme.spring.smooth });
  return (
    <Scene dur={dur}>
      <div style={{ position: "absolute", top: 70, left: 0, right: 0, display: "flex", flexDirection: "column", alignItems: "center", gap: 18 }}>
        <Kicker at={0.1} num={fa(3)}>پروندهٔ دانش{Z}آموز</Kicker>
        <Headline text="همه چیز در یک پرونده" at={0.3} hi={["یک", "پرونده"]} size={84} style={{ justifyContent: "center" }} />
        <Sub at={1} style={{ fontSize: 30 }}>یادداشت{Z}های معاون، غیبت، تأخیر و خروج هر دانش{Z}آموز؛ مرتب و بایگانی{Z}شده.</Sub>
      </div>
      <Enter at={0.55} dist={90} style={{ position: "absolute", left: 430, top: 350 }}>
        <div style={{ position: "relative" }}>
          <Shot src="new/file.png" width={1060} ratio={1250 / 2004} dur={dur} />
          {/* highlight around the archive timeline */}
          <div
            style={{
              position: "absolute", left: 14, top: 268, width: 630, height: 384, borderRadius: 22,
              border: "4px solid #fff", boxShadow: "0 0 0 9999px rgba(11,34,48,0.35)",
              opacity: interpolate(box, [0, 0.5], [0, 1], clamp), scale: String(interpolate(box, [0, 1], [1.08, 1])),
            }}
          />
        </div>
      </Enter>
      {CHIPS.map((chip, i) => (
        <Chip key={chip.label} {...chip} at={2 + i * 0.2} phase={i} />
      ))}
    </Scene>
  );
};

const Chip: React.FC<{ label: string; note: string; color: string; side: "left" | "right"; top: number; at: number; phase: number }> = ({
  label,
  note,
  color,
  side,
  top,
  at,
  phase,
}) => {
  const float = useFloat(phase * 1.3, 7);
  return (
    <Enter
      at={at}
      from={side === "left" ? "left" : "right"}
      dist={70}
      config="snappy"
      style={{ position: "absolute", top: top + float, [side]: 70 }}
    >
      <div
        style={{
          width: 330, padding: "20px 24px", borderRadius: 24, background: "rgba(18,52,71,0.92)",
          border: `1px solid ${colors.line}`, boxShadow: "0 30px 60px -20px rgba(0,0,0,0.6)",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 14, fontSize: 32, fontWeight: 800 }}>
          <span style={{ width: 16, height: 16, borderRadius: 99, background: color }} />
          {label}
        </div>
        <div style={{ fontSize: 24, color: colors.dim, marginTop: 6, marginRight: 30 }}>{note}</div>
      </div>
    </Enter>
  );
};

/* ------------------------------------------------------------------ 5. Outro */
export const Outro: React.FC<{ dur: number; phone: string; domain: string; trialDays: string; tagline?: string }> = ({
  dur,
  phone,
  domain,
  trialDays,
  tagline = FEATURES.join("  ·  "),
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const s = useSec();
  const pop = spring({ frame: frame - 2, fps, config: theme.spring.bouncy });
  const fadeOut = interpolate(frame, [dur - s(0.5), dur - 1], [1, 0], { ...clamp, easing: theme.ease.in });
  const breathe = 1 + Math.sin(frame / 22) * 0.012;
  return (
    <Scene dur={dur} exit={false}>
      <div
        style={{
          position: "absolute", inset: 0, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center",
          gap: 26, opacity: fadeOut,
        }}
      >
        <div style={{ scale: String(pop * breathe), filter: `drop-shadow(0 0 40px ${colors.teal}88)` }}>
          <Logo size={150} />
        </div>
        <Words text="همیار مدرسه" at={0.3} style={{ fontSize: 120, fontWeight: 800, justifyContent: "center" }} />
        <Enter at={0.85} dist={24} style={{ fontSize: 34, color: colors.dim, fontWeight: 500 }}>
          {tagline}
        </Enter>
        <Enter at={1.3} config="bouncy" dist={30} style={{ marginTop: 20 }}>
          <div
            style={{
              padding: "20px 56px", borderRadius: 999, background: colors.hero, color: colors.ink, fontSize: 54, fontWeight: 800,
              boxShadow: `0 0 60px ${colors.hero}66, 0 0 120px ${colors.hero}33`, direction: "ltr", scale: String(breathe),
            }}
          >
            {domain}
          </div>
        </Enter>
        <Enter at={1.7} dist={20} style={{ fontSize: 30, color: colors.dim, display: "flex", gap: 40 }}>
          <span>{fa(trialDays)} روز استفادهٔ رایگان</span>
          <span>پشتیبانی: {phone}</span>
        </Enter>
      </div>
    </Scene>
  );
};

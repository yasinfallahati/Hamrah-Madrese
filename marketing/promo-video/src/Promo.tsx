import { loadFont } from "@remotion/fonts";
import { linearTiming, TransitionSeries } from "@remotion/transitions";
import { fade } from "@remotion/transitions/fade";
import { ReactNode } from "react";
import {
  AbsoluteFill,
  Easing,
  Img,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";

const FONT = "Vazirmatn";
for (const [file, weight] of [
  ["Regular", "400"],
  ["Medium", "500"],
  ["Bold", "700"],
  ["ExtraBold", "800"],
]) {
  loadFont({ family: FONT, url: staticFile(`fonts/Vazirmatn-${file}.woff2`), weight });
}

const NAVY = "#18384b";
const DEEP = "#0f2a3a";
const TEAL = "#187f78";
const MINT = "#8fe3d8";
const PAPER = "#fbfdfc";
const INK = "#1c3443";
const SOFT = "#d7e8f2";
const ROSE = "#c81e43";
const ROSE_SOFT = "#ffe9ec";
const ORANGE = "#f59332";

const ease = Easing.bezier(0.16, 1, 0.3, 1);

const Reveal: React.FC<{ delay?: number; children: ReactNode; style?: React.CSSProperties }> = ({
  delay = 0,
  children,
  style,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <div
      style={{
        ...style,
        opacity: interpolate(frame, [delay * fps, (delay + 0.6) * fps], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        }),
        translate: interpolate(frame, [delay * fps, (delay + 0.8) * fps], ["0px 36px", "0px 0px"], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: ease,
        }),
      }}
    >
      {children}
    </div>
  );
};

const Scene: React.FC<{ background: string; color?: string; children: ReactNode }> = ({
  background,
  color = "#fff",
  children,
}) => (
  <AbsoluteFill dir="rtl" lang="fa" style={{ background, color, fontFamily: FONT }}>
    {children}
  </AbsoluteFill>
);

const Logo: React.FC<{ size: number }> = ({ size }) => (
  <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden>
    <rect width="32" height="32" rx="8" fill="#1f9e8f" />
    <path d="M16 8 4 14l12 6 12-6zM9 17v5c2 2 4.5 3 7 3s5-1 7-3v-5l-7 3.5z" fill="#fff" />
  </svg>
);

const Intro: React.FC = () => (
  <Scene background={NAVY}>
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", textAlign: "center", padding: 140 }}>
      <Reveal><Logo size={170} /></Reveal>
      <Reveal delay={0.3}>
        <div style={{ fontSize: 170, fontWeight: 800, lineHeight: 1.4, marginTop: 24 }}>همیار مدرسه</div>
      </Reveal>
      <Reveal delay={0.9}>
        <div style={{ fontSize: 66, fontWeight: 500, color: SOFT, lineHeight: 1.5 }}>
          سامانهٔ حضور و غیاب، نمره و پیامک به اولیا
        </div>
      </Reveal>
    </AbsoluteFill>
  </Scene>
);

const Question: React.FC = () => (
  <Scene background={DEEP}>
    <AbsoluteFill style={{ justifyContent: "center", padding: 160 }}>
      <Reveal><div style={{ fontSize: 76, color: MINT, fontWeight: 700 }}>هر صبح در مدرسه یک سؤال هست:</div></Reveal>
      <Reveal delay={0.7}>
        <div style={{ fontSize: 150, fontWeight: 800, lineHeight: 1.4, marginTop: 30 }}>چه کسی نیامده؟</div>
      </Reveal>
      <Reveal delay={1.7}>
        <div style={{ fontSize: 150, fontWeight: 800, lineHeight: 1.4 }}>ولی‌اش خبر دارد؟</div>
      </Reveal>
    </AbsoluteFill>
  </Scene>
);

const SHEET_ROWS = [
  { name: "نیما رضایی", status: "حاضر" },
  { name: "آرش بهرامی", status: "غایب", absent: true },
  { name: "هادی توکلی", status: "حاضر" },
  { name: "طاها زمانی", status: "حاضر" },
];

const SheetToSms: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <Scene background={NAVY}>
      <Reveal style={{ position: "absolute", top: 80, right: 120, left: 120 }}>
        <div style={{ fontSize: 88, fontWeight: 800, lineHeight: 1.4 }}>غیبت ثبت می‌شود، پیامک به ولی می‌رسد</div>
      </Reveal>
      <div
        style={{
          position: "absolute", top: 300, right: 120, width: 820, padding: "36px 44px",
          background: PAPER, color: INK, borderRadius: 14,
        }}
      >
        <div style={{ fontSize: 44, fontWeight: 800, paddingBottom: 20, borderBottom: `4px solid ${INK}` }}>
          برگهٔ حضور و غیاب کلاس هفتم الف
        </div>
        {SHEET_ROWS.map((row) => (
          <div
            key={row.name}
            style={{
              display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 46,
              padding: "20px 24px", margin: "0 -24px", borderBottom: "2px solid #dfe9ea",
              background: row.absent
                ? interpolate(frame, [1.2 * fps, 1.6 * fps], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) > 0.5
                  ? ROSE_SOFT
                  : "transparent"
                : "transparent",
              fontWeight: row.absent ? 700 : 400,
            }}
          >
            <span>{row.name}</span>
            <span style={{
              fontWeight: row.absent ? 800 : 500,
              color: row.absent && frame > 1.4 * fps ? ROSE : TEAL,
            }}>
              {row.absent && frame <= 1.4 * fps ? "حاضر" : row.status}
            </span>
          </div>
        ))}
      </div>
      <div
        style={{
          position: "absolute", top: 526, left: 700, height: 0, borderTop: "6px dashed #f0637a",
          width: interpolate(frame, [1.9 * fps, 2.7 * fps], [0, 280], {
            extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease,
          }),
          right: "auto",
          translate: interpolate(frame, [1.9 * fps, 2.7 * fps], ["280px 0px", "0px 0px"], {
            extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease,
          }),
        }}
      />
      <div
        style={{
          position: "absolute", top: 380, left: 120, width: 590,
          opacity: interpolate(frame, [2.6 * fps, 3.2 * fps], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
          translate: interpolate(frame, [2.6 * fps, 3.4 * fps], ["0px 40px", "0px 0px"], {
            extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease,
          }),
        }}
      >
        <div style={{ fontSize: 38, color: SOFT, marginBottom: 14 }}>پیامک به ولی آرش</div>
        <div style={{
          background: TEAL, borderRadius: "36px 36px 36px 8px", padding: "34px 40px",
          fontSize: 46, lineHeight: 1.7, fontWeight: 500,
        }}>
          ولی گرامی، آرش بهرامی دانش‌آموز کلاس هفتم الف امروز غایب بود.
          <br />
          معاونت مدرسه
        </div>
      </div>
    </Scene>
  );
};

const ScreenshotScene: React.FC<{ image: string; title: string; text: string }> = ({ image, title, text }) => {
  const frame = useCurrentFrame();
  const { fps, durationInFrames } = useVideoConfig();
  return (
    <Scene background="#eef6f6" color={INK}>
      <div style={{ position: "absolute", top: 0, bottom: 0, right: 0, width: 660, padding: "0 90px 0 60px", display: "flex", flexDirection: "column", justifyContent: "center" }}>
        <Reveal><div style={{ fontSize: 88, fontWeight: 800, lineHeight: 1.35, color: NAVY }}>{title}</div></Reveal>
        <Reveal delay={0.5}><div style={{ fontSize: 50, lineHeight: 1.65, marginTop: 32, color: "#29454c" }}>{text}</div></Reveal>
      </div>
      <div style={{ position: "absolute", top: 90, bottom: 90, left: 70, width: 1130, overflow: "hidden", borderRadius: 22, boxShadow: "0 30px 70px rgba(24,56,75,.28)", background: "#fff" }}>
        <Img
          src={staticFile(image)}
          style={{
            position: "absolute", top: 0, left: -210, width: 1560,
            scale: interpolate(frame, [0, durationInFrames / fps * fps], [1, 1.05], { extrapolateRight: "clamp" }),
            transformOrigin: "60% 20%",
          }}
        />
      </div>
    </Scene>
  );
};

const Mobile: React.FC = () => (
  <Scene background={NAVY}>
    <div style={{ position: "absolute", top: 0, bottom: 0, right: 140, width: 960, display: "flex", flexDirection: "column", justifyContent: "center" }}>
      <Reveal><div style={{ fontSize: 110, fontWeight: 800, lineHeight: 1.35 }}>روی موبایل و رایانه</div></Reveal>
      <Reveal delay={0.5}><div style={{ fontSize: 70, color: MINT, fontWeight: 700, marginTop: 18 }}>بدون نصب برنامه</div></Reveal>
      <Reveal delay={1}><div style={{ fontSize: 52, color: SOFT, lineHeight: 1.6, marginTop: 28 }}>پنل در مرورگر باز می‌شود و اولیا هم فقط پیامک می‌گیرند.</div></Reveal>
    </div>
    <Reveal delay={0.2} style={{ position: "absolute", top: 90, left: 240 }}>
      <div style={{ width: 420, height: 900, border: `14px solid ${DEEP}`, borderRadius: 54, overflow: "hidden", background: "#fff" }}>
        <Img src={staticFile("shots/mobile-dashboard.png")} style={{ width: "100%" }} />
      </div>
    </Reveal>
  </Scene>
);

const Support: React.FC<{ phone: string }> = ({ phone }) => (
  <Scene background="#e6f5f2" color={INK}>
    <AbsoluteFill style={{ justifyContent: "center", padding: "0 140px" }}>
      <Reveal><div style={{ fontSize: 104, fontWeight: 800, lineHeight: 1.35, color: NAVY }}>ورود اطلاعات مدرسه را به ما بسپارید</div></Reveal>
      <Reveal delay={0.5}><div style={{ fontSize: 76, fontWeight: 800, color: TEAL, marginTop: 10 }}>پشتیبانی رایگان</div></Reveal>
      <Reveal delay={1}>
        <div style={{ fontSize: 56, lineHeight: 1.75, marginTop: 40 }}>
          کلاس‌ها، دانش‌آموزان و شمارهٔ اولیا، درس‌های هر پایه و رشته
        </div>
      </Reveal>
      <Reveal delay={1.6}>
        <div style={{ fontSize: 56, marginTop: 28, fontWeight: 500 }}>
          چت در سایت و تماس با <bdi dir="ltr" style={{ fontWeight: 800, color: TEAL }}>{phone}</bdi>
        </div>
      </Reveal>
    </AbsoluteFill>
  </Scene>
);

const CallToAction: React.FC<{ phone: string; trialDays: string; domain: string }> = ({ phone, trialDays, domain }) => (
  <Scene background={NAVY}>
    <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", textAlign: "center", padding: 120 }}>
      <Reveal><div style={{ fontSize: 150, fontWeight: 800, lineHeight: 1.35 }}>{trialDays} روز رایگان</div></Reveal>
      <Reveal delay={0.5}>
        <div style={{ fontSize: 62, color: SOFT, marginTop: 8 }}>از روز تأیید ثبت‌نام، با حسابداری و شارژ پیامک ماهانه</div>
      </Reveal>
      <Reveal delay={1.1}>
        <div style={{ marginTop: 60, padding: "26px 70px", borderRadius: 24, background: ORANGE, color: "#fff", fontSize: 66, fontWeight: 800 }}>
          درخواست ثبت‌نام مدرسه
        </div>
      </Reveal>
      <Reveal delay={1.6}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 28, marginTop: 50 }}>
          <Logo size={84} />
          <bdi dir="ltr" style={{ fontSize: 84, fontWeight: 800, color: MINT }}>{domain}</bdi>
        </div>
        <div style={{ fontSize: 58, fontWeight: 700, marginTop: 14 }}>
          همیار مدرسه، تماس: <bdi dir="ltr">{phone}</bdi>
        </div>
      </Reveal>
    </AbsoluteFill>
  </Scene>
);

export const HamyarPromo: React.FC<{ phone: string; trialDays: string; domain: string }> = ({ phone, trialDays, domain }) => {
  const { fps } = useVideoConfig();
  const cut = linearTiming({ durationInFrames: 12 });
  return (
    <TransitionSeries>
      <TransitionSeries.Sequence name="معرفی" durationInFrames={5 * fps}><Intro /></TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={cut} />
      <TransitionSeries.Sequence name="سؤال" durationInFrames={5 * fps}><Question /></TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={cut} />
      <TransitionSeries.Sequence name="برگه و پیامک" durationInFrames={10 * fps}><SheetToSms /></TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={cut} />
      <TransitionSeries.Sequence name="تأیید برگه" durationInFrames={7 * fps}>
        <ScreenshotScene image="shots/approvals.png" title="تأیید برگهٔ دبیر" text="دبیر برگه را می‌فرستد و تا تأیید معاون هیچ پیامکی ارسال نمی‌شود." />
      </TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={cut} />
      <TransitionSeries.Sequence name="کارنامه" durationInFrames={6 * fps}>
        <ScreenshotScene image="shots/students.png" title="نمره و کارنامه" text="ورود فهرست از Excel، ثبت نمره توسط دبیر و چاپ کارنامه." />
      </TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={cut} />
      <TransitionSeries.Sequence name="حسابداری" durationInFrames={6 * fps}>
        <ScreenshotScene image="shots/accounting.png" title="حسابداری مدرسه" text="شهریه، بدهی، دریافتی و هزینه، در همهٔ پلن‌ها." />
      </TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={cut} />
      <TransitionSeries.Sequence name="موبایل" durationInFrames={6 * fps}><Mobile /></TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={cut} />
      <TransitionSeries.Sequence name="پشتیبانی" durationInFrames={7 * fps}><Support phone={phone} /></TransitionSeries.Sequence>
      <TransitionSeries.Transition presentation={fade()} timing={cut} />
      <TransitionSeries.Sequence name="پایان" durationInFrames={7 * fps}><CallToAction phone={phone} trialDays={trialDays} domain={domain} /></TransitionSeries.Sequence>
    </TransitionSeries>
  );
};

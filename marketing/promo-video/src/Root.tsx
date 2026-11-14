import { Composition } from "remotion";
import { HamyarPromo } from "./Promo";
import { calculateReleaseMetadata, HamyarRelease, ReleaseProps } from "./whatsnew/Release";
import { HamyarWhatsNew, WHATS_NEW_BEATS } from "./whatsnew/WhatsNew";

const promoProps = { phone: "۰۹۱۱۶۷۲۱۳۴۲", trialDays: "۳۰", domain: "schoolhelper.ir" };

// Real props come from CHANGELOG.md through scripts/release-video.sh; these are for the studio.
const sampleRelease: ReleaseProps = {
  ...promoProps,
  version: "2.2.0",
  date: "2026-11-14",
  summary: "پیامک برای هر غیبت تازه، گزارش دوهفته‌ای والدین با تأیید معاون و صفحهٔ تازه‌های نسخه‌ها.",
  items: [
    { title: "پیامک هر غیبت تازه", text: "دانش‌آموزی که زنگ اول بوده و زنگ دوم نیست دوباره پیامک می‌گیرد" },
    { title: "گزارش دوهفته‌ای والدین", text: "خلاصهٔ غیبت، تأخیر، خروج و نمره، فقط با تأیید معاون" },
  ],
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="HamyarPromo"
        component={HamyarPromo}
        durationInFrames={1674}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={promoProps}
      />
      <Composition
        id="HamyarWhatsNew"
        component={HamyarWhatsNew}
        durationInFrames={WHATS_NEW_BEATS * 18}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={promoProps}
      />
      <Composition
        id="HamyarRelease"
        component={HamyarRelease}
        durationInFrames={300}
        fps={30}
        width={1920}
        height={1080}
        defaultProps={sampleRelease}
        calculateMetadata={calculateReleaseMetadata}
      />
    </>
  );
};

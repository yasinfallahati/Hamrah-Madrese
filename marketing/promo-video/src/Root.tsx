import { Composition } from "remotion";
import { HamyarPromo } from "./Promo";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="HamyarPromo"
      component={HamyarPromo}
      durationInFrames={1674}
      fps={30}
      width={1920}
      height={1080}
      defaultProps={{ phone: "۰۹۱۱۶۷۲۱۳۴۲", trialDays: "۳۰", domain: "schoolhelper.ir" }}
    />
  );
};

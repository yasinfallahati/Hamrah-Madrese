import { Composition } from "remotion";
import { HamrahPromo } from "./Promo";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="HamrahPromo"
      component={HamrahPromo}
      durationInFrames={1674}
      fps={30}
      width={1920}
      height={1080}
      defaultProps={{ phone: "۰۹۱۱۶۷۲۱۳۴۲", trialDays: "۳۰" }}
    />
  );
};

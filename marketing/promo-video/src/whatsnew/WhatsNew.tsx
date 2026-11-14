import React from "react";
import { AbsoluteFill, Audio, Sequence, staticFile, useVideoConfig } from "remotion";
import { Access, Hook, Outro, Report, StudentFile } from "./scenes";
import { theme } from "./theme";

// Scene lengths in music beats (100 BPM => 0.6 s per beat).
const SCENES = [7, 22, 19, 19, 11] as const;
export const WHATS_NEW_BEATS = SCENES.reduce((a, b) => a + b, 0);

type Props = { phone: string; trialDays: string; domain: string };

type Cue = { at: number; src: string; volume: number }; // `at` in seconds inside a scene

// SFX per scene, placed 2-3 frames before the visual lands.
const CUES: Cue[][] = [
  [
    { at: 0, src: "hit", volume: 0.8 },
    { at: 0.38, src: "pop", volume: 0.35 },
    { at: 1.72, src: "pop", volume: 0.3 },
    { at: 1.89, src: "pop", volume: 0.3 },
    { at: 2.06, src: "pop", volume: 0.3 },
  ],
  [
    { at: 0.35, src: "whoosh-soft", volume: 0.5 },
    { at: 2.12, src: "pop", volume: 0.5 },
    { at: 4.98, src: "whoosh-soft", volume: 0.5 },
    { at: 6.3, src: "whoosh-soft", volume: 0.25 },
    { at: 7.42, src: "click", volume: 0.8 },
    { at: 7.58, src: "chime", volume: 0.55 },
    { at: 7.92, src: "pop", volume: 0.35 },
  ],
  [
    ...Array.from({ length: 10 }, (_, i) => ({ at: 0.6 + i * 0.3, src: "tick", volume: 0.25 })),
    { at: 3.55, src: "hit", volume: 0.5 },
    { at: 4.0, src: "whoosh-soft", volume: 0.5 },
    { at: 4.88, src: "ding", volume: 0.6 },
    { at: 8.3, src: "pop", volume: 0.35 },
  ],
  [
    { at: 0.45, src: "whoosh-soft", volume: 0.5 },
    ...Array.from({ length: 4 }, (_, i) => ({ at: 1.92 + i * 0.2, src: "pop", volume: 0.3 })),
    { at: 5.12, src: "whoosh-soft", volume: 0.3 },
  ],
  [
    { at: 0, src: "hit", volume: 0.7 },
    { at: 1.25, src: "chime", volume: 0.4 },
  ],
];

export const HamyarWhatsNew: React.FC<Props> = ({ phone, trialDays, domain }) => {
  const { fps } = useVideoConfig();
  const beat = Math.round(theme.beatSeconds * fps);
  const lengths = SCENES.map((b) => b * beat);
  const starts = lengths.map((_, i) => lengths.slice(0, i).reduce((a, b) => a + b, 0));
  const views = [
    <Hook dur={lengths[0]} />,
    <Access dur={lengths[1]} />,
    <Report dur={lengths[2]} />,
    <StudentFile dur={lengths[3]} />,
    <Outro dur={lengths[4]} phone={phone} trialDays={trialDays} domain={domain} />,
  ];
  return (
    <AbsoluteFill style={{ background: theme.colors.bg }}>
      <Audio src={staticFile("sfx/music.wav")} volume={0.24} />
      {views.map((view, i) => (
        <Sequence key={i} from={starts[i]} durationInFrames={lengths[i]}>
          {view}
        </Sequence>
      ))}
      {/* whoosh into every cut */}
      {starts.slice(1).map((start) => (
        <Sequence key={`w${start}`} from={start - Math.round(0.25 * fps)} durationInFrames={Math.round(0.6 * fps)}>
          <Audio src={staticFile("sfx/whoosh.wav")} volume={0.55} />
        </Sequence>
      ))}
      {CUES.flatMap((cues, i) =>
        cues.map((cue, j) => (
          <Sequence key={`${i}-${j}`} from={starts[i] + Math.round(cue.at * fps)} durationInFrames={Math.round(1.5 * fps)}>
            <Audio src={staticFile(`sfx/${cue.src}.wav`)} volume={cue.volume} />
          </Sequence>
        )),
      )}
    </AbsoluteFill>
  );
};

#!/usr/bin/env bash
# Render the promo video of a version from its CHANGELOG.md section and publish a light copy for the site.
#   bash marketing/promo-video/scripts/release-video.sh            # the version in VERSION
#   bash marketing/promo-video/scripts/release-video.sh 2.2.0
# Output: marketing/promo-video/out/release-v<version>.mp4 (full quality)
#         static/videos/releases/v<version>.mp4 (720p, shown on /whats-new/)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
VERSION="${1:-$(tr -d '[:space:]' < "$ROOT/VERSION")}"
OUT="$HERE/out"
SITE_DIR="$ROOT/static/videos/releases"
mkdir -p "$OUT" "$SITE_DIR"

cd "$HERE"
[ -d node_modules ] || npm ci
props="$OUT/release-v$VERSION.json"
node scripts/release-props.mjs "$ROOT/CHANGELOG.md" "$VERSION" > "$props"

browser=()
for candidate in "${CHROME:-}" /usr/bin/google-chrome /usr/bin/chromium /usr/bin/chromium-browser; do
  if [ -n "$candidate" ] && [ -x "$candidate" ]; then
    browser=(--browser-executable="$candidate" --chrome-mode=chrome-for-testing)
    break
  fi
done

raw="$OUT/release-v$VERSION.raw.mp4"
npx remotion render src/index.ts HamyarRelease "$raw" --props="$props" --codec h264 --crf 17 --overwrite --log=error "${browser[@]}"
# Loudness to the usual web level; the picture is copied as is.
ffmpeg -v error -y -i "$raw" -c:v copy -af loudnorm=I=-16:TP=-1.5:LRA=11 -c:a aac -b:a 192k -ar 48000 "$OUT/release-v$VERSION.mp4"
rm -f "$raw"
# A light copy for the site.
ffmpeg -v error -y -i "$OUT/release-v$VERSION.mp4" -vf scale=1280:-2 -c:v libx264 -crf 28 -preset slow \
  -c:a aac -b:a 96k -movflags +faststart "$SITE_DIR/v$VERSION.mp4"
# Poster: the title card, shown before the video plays.
ffmpeg -v error -y -ss 2.6 -i "$SITE_DIR/v$VERSION.mp4" -frames:v 1 -q:v 4 "$SITE_DIR/v$VERSION.jpg"
echo "Video: $OUT/release-v$VERSION.mp4"
echo "Site:  $SITE_DIR/v$VERSION.mp4 ($(du -h "$SITE_DIR/v$VERSION.mp4" | cut -f1))"

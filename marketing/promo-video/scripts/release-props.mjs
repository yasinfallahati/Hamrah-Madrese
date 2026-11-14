// Reads one version's section of CHANGELOG.md and prints the props of the HamyarRelease video.
// Usage: node scripts/release-props.mjs <CHANGELOG.md> <version>
// Same rules as deputy/releases.py: the "> " line is the summary, and only feature sections count.
import { readFileSync } from "node:fs";

const [path, version] = process.argv.slice(2);
if (!path || !version) {
  console.error("usage: release-props.mjs <CHANGELOG.md> <version>");
  process.exit(2);
}

const PUBLIC_SECTIONS = ["قابلیت‌های تازه", "تغییرات مهم"];
const MAX_ITEMS = 6;
const MAX_TEXT = 120;

const lines = readFileSync(path, "utf8").split(/\r?\n/);
let inside = false;
let section = null;
const release = { version, date: "", summary: "", items: [] };

for (const raw of lines) {
  const line = raw.trim();
  const heading = line.match(/^## (\d+\.\d+\.\d+)(?:\s+—\s+(.+?))?\s*$/);
  if (heading) {
    if (inside) break;
    inside = heading[1] === version;
    release.date = inside ? (heading[2] || "").trim() : "";
    continue;
  }
  if (!inside) continue;
  if (line.startsWith("### ")) section = line.slice(4).trim();
  else if (line.startsWith("> ") && !release.items.length && !section) release.summary = line.slice(2).trim();
  else if (line.startsWith("- ") && (section === null || PUBLIC_SECTIONS.includes(section))) {
    const match = line.match(/^- (?:\*\*(.+?)\*\*\s*)?(.*)$/);
    const title = (match[1] || "").replace(/[:：]\s*$/, "").trim();
    release.items.push({ title, text: shorten(stripMarkdown(match[2])) });
  }
}

if (!inside && !release.items.length && !release.summary) {
  console.error(`CHANGELOG has no section for ${version}`);
  process.exit(1);
}
release.items = release.items.slice(0, MAX_ITEMS).map((item, i) => ({
  // An item without a bold title uses its own text as the headline.
  title: item.title || item.text,
  text: item.title ? item.text : "",
  index: i,
}));
console.log(JSON.stringify(release, null, 2));

function stripMarkdown(text) {
  return text.replace(/`([^`]+)`/g, "$1").replace(/\*\*/g, "").trim();
}

// The first sentence, so a long changelog line still fits on screen.
function shorten(text) {
  const first = text.split(/(?<=[.؛!؟])\s/)[0].replace(/[.؛]$/, "");
  return first.length <= MAX_TEXT ? first : `${first.slice(0, MAX_TEXT).replace(/\s+\S*$/, "")}…`;
}

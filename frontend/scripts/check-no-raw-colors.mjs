import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

const roots = [
  resolve(import.meta.dirname, "../src/components"),
  resolve(import.meta.dirname, "../src/features"),
];

const hexRegex = /#[0-9a-fA-F]{3,8}\b/g;
const offSystemTailwind = /\b(?:bg|text|border|ring)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose)-\d+\b/g;

function walk(dir) {
  let files = [];
  for (const name of readdirSync(dir)) {
    const full = join(dir, name);
    const st = statSync(full);
    if (st.isDirectory()) {
      files = files.concat(walk(full));
    } else if (/\.(ts|tsx|css)$/.test(name)) {
      files.push(full);
    }
  }
  return files;
}

const violations = [];
for (const root of roots) {
  for (const file of walk(root)) {
    const content = readFileSync(file, "utf-8");
    const hexHits = content.match(hexRegex);
    if (hexHits) {
      violations.push(`${file}: raw hex colour(s) found (${hexHits.join(", ")})`);
    }
    const twHits = content.match(offSystemTailwind);
    if (twHits) {
      violations.push(`${file}: off-system Tailwind colour(s) found (${twHits.join(", ")})`);
    }
  }
}

if (violations.length > 0) {
  console.error("Colour token violation:\n" + violations.join("\n"));
  process.exit(1);
}
console.log("Token check passed: zero raw hex or off-system colours in components/ and features/.");

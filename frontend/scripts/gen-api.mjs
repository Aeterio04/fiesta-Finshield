import { execFileSync, execSync } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const frontendDir = resolve(import.meta.dirname, "..");
const repoRoot = resolve(frontendDir, "..");
const outputPath = resolve(frontendDir, "src/lib/api/schema.d.ts");
const serverUrl = process.env.FINSHIELD_OPENAPI_URL ?? "http://127.0.0.1:8000/openapi.json";

async function generateFromUrlOrApp() {
  let schemaJson = null;
  try {
    const res = await fetch(serverUrl, { signal: AbortSignal.timeout(1500) });
    if (res.ok) {
      schemaJson = await res.text();
    }
  } catch {
    // Fallback to exporting OpenAPI directly from backend.api.main:app
  }

  if (!schemaJson) {
    const pyBin = process.platform === "win32" ? "py" : "python3";
    const pyArgs = process.platform === "win32"
      ? ["-3.11", "-c", "import json; from backend.api.main import app; print(json.dumps(app.openapi()))"]
      : ["-c", "import json; from backend.api.main import app; print(json.dumps(app.openapi()))"];
    schemaJson = execFileSync(pyBin, pyArgs, { cwd: repoRoot, encoding: "utf-8" });
  }

  const dir = mkdtempSync(join(tmpdir(), "finshield-openapi-"));
  const specFile = join(dir, "openapi.json");
  try {
    writeFileSync(specFile, schemaJson, "utf-8");
    const bin = process.platform === "win32" ? "npx.cmd" : "npx";
    execSync(`${bin} openapi-typescript "${specFile}" -o "${outputPath}"`, {
      cwd: frontendDir,
      stdio: "inherit",
    });
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

await generateFromUrlOrApp();

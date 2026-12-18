// The built page script is committed (the Machine has no Node), so it must match src/.
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createRequire } from "node:module";

const webDir = join(import.meta.dirname, "..");
const committedDir = join(webDir, "..", "gpu_task_manager", "static");

test("committed page script matches a fresh build of src/ (run `npm run build` if this fails)", () => {
  const outDir = mkdtempSync(join(tmpdir(), "gpu-task-manager-build-"));
  try {
    const tsc = createRequire(import.meta.url).resolve("typescript/bin/tsc");
    execFileSync(process.execPath, [tsc, "-p", join(webDir, "tsconfig.json"), "--outDir", outDir]);
    for (const file of readdirSync(outDir)) {
      const fresh = readFileSync(join(outDir, file), "utf8");
      const committed = readFileSync(join(committedDir, file), "utf8");
      assert.equal(committed, fresh, `${file} is out of date`);
    }
  } finally {
    rmSync(outDir, { recursive: true, force: true });
  }
});

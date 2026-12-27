import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { stripLocalUkData } from "../vite.config.js";

test("the build drops dist/data/uk/local and keeps the committed UK data", async () => {
  const root = await mkdtemp(path.join(os.tmpdir(), "povcalc-vite-"));
  try {
    const out = path.join(root, "dist");
    await mkdir(path.join(out, "data", "uk", "local"), { recursive: true });
    await writeFile(path.join(out, "data", "uk", "local", "summary.json"), "{}");
    await writeFile(path.join(out, "data", "uk", "summary.json"), "{}");
    const plugin = stripLocalUkData();
    assert.equal(plugin.apply, "build");
    plugin.configResolved({ root, build: { outDir: "dist" } });
    await plugin.closeBundle();
    assert.equal(existsSync(path.join(out, "data", "uk", "local")), false);
    assert.equal(existsSync(path.join(out, "data", "uk", "summary.json")), true);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

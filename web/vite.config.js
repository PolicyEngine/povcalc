import { rm } from "node:fs/promises";
import path from "node:path";
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

/**
 * Vite copies everything under public/ into the build, including the
 * gitignored public/data/uk/local/ folder of real Microcosm UK outputs
 * (private, FRS/SPI-derived). The dev server keeps serving it; this plugin
 * deletes the copy from the build output so it can never be deployed.
 */
export function stripLocalUkData() {
  let outDir = "dist";
  return {
    name: "povcalc-strip-local-uk-data",
    apply: "build",
    configResolved(config) {
      outDir = path.resolve(config.root, config.build.outDir);
    },
    async closeBundle() {
      await rm(path.join(outDir, "data", "uk", "local"), {
        recursive: true,
        force: true,
      });
    },
  };
}

export default defineConfig({
  base: process.env.VITE_BASE_PATH || "/",
  plugins: [tailwindcss(), react(), stripLocalUkData()],
  server: {
    port: 4173,
    strictPort: true,
  },
});

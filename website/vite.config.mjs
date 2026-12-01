import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { localDownloadPlugin } from "./scripts/local-download-plugin.mjs";
import { renderFilingLinks } from "./scripts/filing-links.mjs";
import { latestFromResources, latestPath } from "./scripts/latest-manifest.mjs";

const manifest = JSON.parse(readFileSync(new URL("./content/resources.json", import.meta.url), "utf8"));

export default defineConfig({
  build: {
    outDir: "dist/client",
  },
  optimizeDeps: {
    include: ["react", "react-dom/client"],
  },
  server: {
    host: "127.0.0.1",
    allowedHosts: ["localhost"],
    warmup: {
      clientFiles: ["./src/main.jsx"],
    },
  },
  plugins: [react(), {
    name: "static-filing-links",
    transformIndexHtml(html) {
      return html.replace("<!-- filing-links -->", () => renderFilingLinks());
    },
  }, {
    name: "public-update-manifest",
    generateBundle() {
      if (manifest.apk.publiclyApproved === true) {
        this.emitFile({ type: "asset", fileName: latestPath,
          source: JSON.stringify(latestFromResources(manifest), null, 2) + "\n" });
      }
    },
  }, localDownloadPlugin({
    repositoryRoot: fileURLToPath(new URL("../", import.meta.url)),
    manifest,
  })],
});

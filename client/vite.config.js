import { env } from "node:process";
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { PUBLIC_PAGES, applyPage, llmsText, notFoundPage, sitemapXml } from "./src/seo/publicPages.js";

// Each public page gets its own HTML file (dist/pricing/index.html and dist/pricing.html, ...) carrying its own title, description,
// link-preview tags and plain text, so crawlers and link previews read them without running JavaScript.
// The app inside is the same one: React replaces the text on start, and every other path still gets index.html.
function seoPages() {
  return {
    name: "seo-pages",
    apply: "build",
    writeBundle(options) {
      const dir = options.dir;
      const html = readFileSync(join(dir, "index.html"), "utf8");
      for (const page of PUBLIC_PAGES) {
        const written = applyPage(html, page, env);
        if (page.path === "/") { writeFileSync(join(dir, "index.html"), written); continue; }
        // Hosts differ in which file answers /pricing: pricing/index.html or pricing.html. Both are written.
        const slug = page.path.slice(1);
        mkdirSync(join(dir, slug), { recursive: true });
        writeFileSync(join(dir, slug, "index.html"), written);
        writeFileSync(join(dir, `${slug}.html`), written);
      }
      // The sitemap is dated the day the site was built; llms.txt describes DukaFlow for AI assistants; 404.html is
      // what the host sends, with status 404, for a page that does not exist (see docs/seo.md for the host's rewrites).
      writeFileSync(join(dir, "sitemap.xml"), sitemapXml(new Date().toLocaleDateString("en-CA", { timeZone: "Africa/Nairobi" })));
      writeFileSync(join(dir, "llms.txt"), llmsText());
      writeFileSync(join(dir, "404.html"), notFoundPage(html));
    },
  };
}
export default defineConfig({
  plugins: [react(), tailwindcss(), seoPages()],
  // SweetAlert's default build injects its own styles at runtime, unlayered, so they beat the app's theme and dialogs
  // stay white with unreadable text. Its plain build injects nothing: its styles are imported in index.css under the
  // app's own, and the dialogs wear the app theme (base.css, .appDialog).
  resolve: { alias: [{ find: /^sweetalert2$/, replacement: "sweetalert2/dist/sweetalert2.esm.js" }] },
  server: { proxy: { "/api": (env.VITE_API_PROXY || "http://127.0.0.1:8000"), "/media": (env.VITE_API_PROXY || "http://127.0.0.1:8000"), "/platform-admin": (env.VITE_API_PROXY || "http://127.0.0.1:8000") } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test-setup.js",
    exclude: ["e2e/**", "node_modules/**"],
  },
});

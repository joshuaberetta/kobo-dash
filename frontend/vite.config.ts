// Builds the viewer and the owner's layout editor into the Python package, served at
// /viewer/ (app.py), with their shells at /d/{slug} (viewer.py) and
// /admin/d/{slug}/layout (editor.py). `npm run dev` proxies the API to a local kobo-dash on :8101.
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  base: "/viewer/",
  build: {
    outDir: "../src/kobo_dash/viewer",
    emptyOutDir: true,
    // No inline scripts or styles: the page's CSP allows only 'self'.
    assetsInlineLimit: 0,
    modulePreload: { polyfill: false },
    rollupOptions: { input: { viewer: "index.html", editor: "editor.html" } },
  },
  server: { proxy: { "/api": "http://127.0.0.1:8101", "/admin/api": "http://127.0.0.1:8101" } },
});

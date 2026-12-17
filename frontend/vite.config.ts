import { fileURLToPath } from "node:url";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const apiProxyTarget = process.env.VITE_API_PROXY ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      "@": fileURLToPath(new URL("./src", import.meta.url)),
    },
  },
  build: {
    rolldownOptions: {
      output: {
        // One 672 kB chunk meant every deploy invalidated the whole bundle for a browser cache that
        // had already downloaded React. Splitting the frameworks out keeps their hashes stable
        // across application changes and removes the chunk-size warning. One group whose name is
        // chosen per module is Rolldown's own form of the earlier `manualChunks` function.
        codeSplitting: {
          groups: [
            {
              debugName: "frameworks",
              name(id) {
                if (!id.includes("node_modules")) return null;
                if (/node_modules[\\/](react|react-dom|scheduler)[\\/]/.test(id)) return "react";
                if (id.includes("react-router")) return "router";
                if (id.includes("@tanstack")) return "query";
                if (id.includes("lucide-react")) return "icons";
                return "vendor";
              },
            },
          ],
        },
      },
    },
  },
  server: {
    port: 5173,
    // As Caddy and the backend answer: no address of an installation is listed by a search engine.
    headers: { "X-Robots-Tag": "noindex, nofollow" },
    // The backend's paths, as Caddy forwards them. `/.well-known`, `/robots.txt`, `/authorize`,
    // `/token` and `/register` get the backend's 404 rather than the shell with a 200, so a client
    // that probes for OAuth after a 401 learns that there is none.
    proxy: {
      "/api": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/docs": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/openapi.json": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/llms.txt": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/llms/": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/mcp": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/.well-known": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/robots.txt": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/authorize": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/token": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
      "/register": {
        target: apiProxyTarget,
        changeOrigin: false,
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/tests/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    // Half the logical processors, not vitest's default of all but one. On a processor with
    // hyperthreads or efficiency cores the extra workers share cores, so the suite takes no less
    // time and every test takes up to twice as long, which puts a test with many steps past its
    // 5 s. Measured on 24 logical processors: 23 workers 81 s, 12 workers 77 s, 8 workers 84 s.
    maxWorkers: "50%",
    // `pnpm test:coverage` (CI): every source file counts, tested or not, and the floors are the
    // measured values, so coverage can only go up. Raise them when it does.
    coverage: {
      provider: "v8",
      include: ["src/**/*.{ts,tsx}"],
      exclude: ["src/**/*.test.{ts,tsx}", "src/tests/**", "src/**/*.d.ts"],
      reporter: ["text-summary", "html"],
      reportsDirectory: "coverage",
      thresholds: { statements: 23.5, branches: 15.3, functions: 15, lines: 23.5 },
    },
  },
});

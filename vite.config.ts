import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  root: "apps/web",
  build: {
    outDir: "../../dist",
    emptyOutDir: true,
    rollupOptions: {
      output: {
        // Only the chart libraries go in "charts", so the landing page never needs it.
        manualChunks(id) {
          if (
            /node_modules\/(recharts|recharts-scale|react-smooth|victory-vendor|d3-[a-z-]+|decimal\.js-light|eventemitter3|lodash)\//.test(
              id,
            )
          )
            return "charts";
          if (id.includes("node_modules/lucide-react/")) return "icons";
          // React is shared by every chunk; named here so it never lands in "charts".
          if (/node_modules\/(react|react-dom|scheduler)\//.test(id))
            return "react";
        },
      },
    },
  },
  server: {
    strictPort: true,
    proxy: {
      // xfwd passes the browser's host on, so report links and QR codes use it.
      "/api": {
        target: process.env.VITE_API_TARGET || "http://127.0.0.1:8000",
        changeOrigin: true,
        xfwd: true,
      },
    },
  },
});

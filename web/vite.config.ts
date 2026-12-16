import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Dev server: proxies /api to a running backend. IAN_API picks it (default the local one on :8000)
// and IAN_TOKEN, if set, is sent as the bearer token so a dev tab needs no login.
const apiTarget = process.env.IAN_API || "http://127.0.0.1:8000";
const token = process.env.IAN_TOKEN || "";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    port: Number(process.env.PORT || 5173),
    proxy: {
      "/api/voice/live": {
        target: process.env.IAN_LIVE_TARGET || apiTarget,
        ws: true,
        configure: (proxy) => {
          if (token) proxy.on("proxyReqWs", (req) => req.setHeader("Authorization", `Bearer ${token}`));
        },
      },
      "/api": {
        target: apiTarget,
        changeOrigin: true,
        configure: (proxy) => {
          if (!token) return;
          proxy.on("proxyReq", (req) => req.setHeader("Authorization", `Bearer ${token}`));
        },
      },
    },
  },
});

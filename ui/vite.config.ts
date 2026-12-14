import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  server: {
    fs: { allow: [".", "../examples"] },
    proxy: { "/api": "http://localhost:3000" },
  },
});

import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// On Vercel, vercel.json sends these paths to the backend. Locally, this does.
const backend = "^/(auth|users|config|stories|runs|health|docs|redoc|openapi\\.json)(/|\\?|$)";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173, strictPort: true, proxy: { [backend]: "http://localhost:8000" } },
});

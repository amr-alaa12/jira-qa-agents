import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Everything that is not a file of the front end goes to the backend, as in vercel.json.
const backend = "^/(?!$|\\?|@|index\\.html|src/|node_modules/|favicon\\.svg)";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173, strictPort: true, proxy: { [backend]: "http://localhost:8000" } },
});

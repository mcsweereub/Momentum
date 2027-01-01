import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `vite build`               -> dist/         the standalone app (served by the Python API)
// `vite build --mode module` -> dist-module/  a library the hub imports (React left to the hub)
//
// `vite build --mode phone`  -> dist-phone/   the phone web app (phone/, served by `momentum-phone`)
export default defineConfig(({ mode }) =>
  mode === "phone"
    ? {
        root: "phone",
        plugins: [react()],
        build: { outDir: "../dist-phone", emptyOutDir: true },
      }
    : mode === "module"
    ? {
        plugins: [react()],
        build: {
          outDir: "dist-module",
          lib: { entry: "src/module.tsx", formats: ["es"], fileName: () => "momentum-ui.js" },
          rollupOptions: { external: ["react", "react-dom", "react/jsx-runtime"] },
          cssFileName: "momentum-ui",
        },
      }
    : {
        plugins: [react()],
        build: { outDir: "dist" },
        // `npm run dev`: run `uv run momentum-api --dev` (port 8768) alongside; same-origin via proxy.
        server: { proxy: { "/api": "http://127.0.0.1:8768", "/health": "http://127.0.0.1:8768" } },
      },
);

import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

declare const process: { env: { CHAI_URL?: string } };

const backend = {
  target: process.env.CHAI_URL || "http://127.0.0.1:24240",
  // Chai compares the browser's Origin with Host for sign-in and writes.
  changeOrigin: false,
};

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": backend,
      "/mcp": backend,
    },
  },
  build: {
    target: "es2022",
    // It lists every chunk and its imports for scripts/budget.mjs.
    manifest: true,
    // Every browser with popovers, which the dashboard needs, preloads modules.
    modulePreload: { polyfill: false },
    rollupOptions: {
      output: {
        codeSplitting: {
          includeDependenciesRecursively: false,
          groups: [
            // Street and other pages share these small modules. Group them
            // with the frame to avoid repeating imports and preload lists.
            {
              name: "first",
              test: /(?:index\.html|src[\\/](query[\\/](setup|collection|ai)|screens[\\/](today[\\/]data|sources[\\/](labels|StartNotice)|applications[\\/]words)|ui[\\/](AtDoor|Reel|useLocalDay)|shell[\\/]OldData)\.tsx?)$/,
              includeDependenciesRecursively: true,
              priority: 1,
            },
            // The parts of sheets and forms, which most pages load together.
            {
              name: "forms",
              test: /src[\\/]ui[\\/](Anew|Choice|Field|host|Leaving|Menu|Over|Sheet|SiteLink|Table|useSettled)\.tsx?$/,
            },
            // Small parts of the sheets that save something.
            {
              name: "saving",
              test: /src[\\/](ui[\\/](Both|Fields)|screens[\\/]applications[\\/]Refused)\.tsx?$/,
            },
            // The files a person picks, and how they reach chai.
            {
              name: "files",
              test: /src[\\/](ui[\\/]files|api[\\/]upload)\.ts$/,
            },
            // Whether checks run, and what they wait for.
            {
              name: "standing-still",
              test: /screens[\\/](settings[\\/]gate|sources[\\/]waiting)\.tsx?$/,
            },
            // Count hints on the desk without loading the PDF viewer.
            {
              name: "desk",
              test: /screens[\\/]desk[\\/](data|files|hints|last|papers|parts|queue|sheets|words)\.tsx?$/,
              minShareCount: 2,
            },
            // The CV requests are also used by the permission sheet on its own.
            {
              name: "desk-cv",
              test: /screens[\\/]desk[\\/]cv\.ts$/,
            },
            // A paper and its findings when the person opens it.
            {
              name: "desk-paper",
              test: /screens[\\/]desk[\\/](findings|Paper|PaperSheet)\.tsx?$/,
              minShareCount: 2,
            },
            // What happened.
            {
              name: "desk-past",
              test: /screens[\\/]desk[\\/](history|Notes|patches)\.tsx?$/,
              minShareCount: 2,
            },
          ],
        },
      },
    },
  },
});

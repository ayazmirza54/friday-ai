import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

/** Same rule as backend/jarvis/config.py and src-tauri/src/lib.rs. */
function dataDir(): string {
  if (process.env.JARVIS_DATA_DIR) return process.env.JARVIS_DATA_DIR;
  if (process.platform === "win32") {
    return join(process.env.LOCALAPPDATA ?? join(homedir(), "AppData", "Local"), "Jarvis");
  }
  if (process.platform === "darwin") {
    return join(homedir(), "Library", "Application Support", "Jarvis");
  }
  return join(process.env.XDG_DATA_HOME ?? join(homedir(), ".local", "share"), "jarvis");
}

/**
 * Browser-only development (`npm run dev` without Tauri) has no native shell
 * to hand over the API token, so the dev server reads the shared token file
 * and injects it. Production builds never embed a token: the Tauri shell
 * supplies it at runtime.
 */
function devToken(): string {
  if (process.env.JARVIS_API_TOKEN) return process.env.JARVIS_API_TOKEN;
  const dir = dataDir();
  const file = join(dir, "api_token");
  if (existsSync(file)) {
    const token = readFileSync(file, "utf8").trim();
    if (token) return token;
  }
  mkdirSync(dir, { recursive: true });
  const token = randomBytes(32).toString("base64url");
  writeFileSync(file, token, { mode: 0o600 });
  return token;
}

export default defineConfig(({ command }) => ({
  plugins: [react(), tailwindcss()],
  clearScreen: false,
  server: { port: 1420, strictPort: true, host: "127.0.0.1" },
  define: {
    __JARVIS_BACKEND_URL__: JSON.stringify(
      process.env.JARVIS_BACKEND_URL ?? "http://127.0.0.1:8765",
    ),
    __JARVIS_DEV_TOKEN__: JSON.stringify(command === "serve" ? devToken() : ""),
  },
  build: { target: "es2022", sourcemap: false },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
}));

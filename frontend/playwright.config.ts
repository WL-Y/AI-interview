import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:3392",
    channel: process.env.BROWSER_CHANNEL || undefined,
  },
  webServer: process.env.E2E_EXTERNAL ? undefined : [
    {
      command: `"${process.env.TEST_PYTHON || "python"}" -m uvicorn app.main:app --app-dir ../backend --host 127.0.0.1 --port 8392`,
      url: "http://127.0.0.1:8392/health",
      env: {
        DEEPSEEK_API_KEY: "", QWEN_API_KEY: "", VOLCANO_STT_TOKEN: "", VOLCANO_TTS_TOKEN: "",
        SESSION_DB_PATH: "", LEARNING_DB_PATH: ":memory:", PYTHONIOENCODING: "utf-8",
      },
    },
    {
      command: "node node_modules/next/dist/bin/next dev -H 127.0.0.1 -p 3392",
      url: "http://127.0.0.1:3392",
      env: { BACKEND_URL: "http://127.0.0.1:8392", NEXT_TELEMETRY_DISABLED: "1" },
    },
  ],
});

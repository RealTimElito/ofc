import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e", workers: 1, use: { baseURL: "http://127.0.0.1:28182", headless: true },
  reporter: [["list"], ["json", { outputFile: process.env.OFC_PLAYWRIGHT_REPORT || "../evidence/playwright.json" }]],
  webServer: [
    { command: "cd .. && PYTHONPATH=backend ${OFC_PYTHON:-python3} scripts/e2e_server.py", url: "http://127.0.0.1:28181/api/health", reuseExistingServer: false },
    { command: "OFC_TEST_API_URL=http://127.0.0.1:28181 npm run dev -- --host 127.0.0.1 --port 28182 --strictPort", url: "http://127.0.0.1:28182", reuseExistingServer: false },
  ],
});

import { defineConfig } from "@playwright/test";
const baseURL = `http://127.0.0.1:${process.env.AQP_TEST_PORT || "8011"}`;
const demoPort = String(Number(process.env.AQP_TEST_PORT || "8011") + 1);
const serverCommand = "..\\.venv\\Scripts\\python.exe ..\\backend\\tests\\browser_server.py";
export default defineConfig({
  testDir: "tests",
  workers: 1,
  use: {
    baseURL,
    headless: true,
    ...(process.env.AQP_BROWSER ? { channel: process.env.AQP_BROWSER } : {}),
  },
  webServer: [
    { command: serverCommand, url: baseURL, reuseExistingServer: false, timeout: 30000 },
    {
      command: serverCommand,
      url: "http://127.0.0.1:" + demoPort,
      env: { AQP_TEST_PORT: demoPort, AQP_BROWSER_DEMO: "1" },
      reuseExistingServer: false,
      timeout: 30000,
    },
  ],
});

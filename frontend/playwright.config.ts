import { defineConfig } from "@playwright/test";

/** E2E smoke — asli browser ke saath asli app.
 *
 *  Backend (:8000) already running hona chahiye — agar down ho to tests
 *  honestly SKIP hote hain (koi fake pass nahi). Frontend (:3000) khud
 *  start hota hai agar upar na ho (reuseExistingServer).
 */
const FE = process.env.E2E_FE_URL ?? "http://localhost:3000";

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 15_000 },
  retries: 0,
  reporter: [["list"]],
  fullyParallel: false,
  workers: 1,
  use: {
    baseURL: FE,
    trace: "retain-on-failure",
    video: "off",
  },
  webServer: [
    {
      command: "npm run dev",
      url: FE,
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
});

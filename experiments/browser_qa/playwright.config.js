const { defineConfig, devices } = require("@playwright/test");

module.exports = defineConfig({
  testDir: "./tests",
  forbidOnly: !!process.env.CI,
  retries: 0,
  workers: 1,
  timeout: 30000,
  reporter: [["list"], ["json", { outputFile: "browser-qa-report.json" }]],
  outputDir: "browser-qa-artifacts",
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
    ...devices["Desktop Chrome"],
  },
  webServer: {
    command: "python3 -m http.server 4173 --directory ../../site",
    url: "http://127.0.0.1:4173/control-center.html",
    timeout: 30000,
    reuseExistingServer: !process.env.CI,
  },
});

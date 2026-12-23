import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir:"./tests",
  expect:{timeout:20000}, timeout:90000,
  workers:1,
  use:{
    baseURL:process.env.TEST_URL || "http://localhost:3000",
    launchOptions:{
      executablePath:process.env.CHROME_PATH,
      args:["--use-fake-device-for-media-stream"]
    }
  }
});

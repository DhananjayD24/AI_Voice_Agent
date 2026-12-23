import type { NextConfig } from "next";

const config: NextConfig = {
  output: "standalone",
  devIndicators: false,
  async rewrites() {
    const backend = process.env.BACKEND_URL || "http://127.0.0.1:8000";
    return ["hotel", "token", "bookings", "callbacks"].map(path => ({
      source: "/api/" + path, destination: backend + "/api/" + path,
    }));
  },
};
export default config;

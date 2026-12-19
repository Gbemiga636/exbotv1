import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}", "./lib/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#080d18",
        panel: "#121c2d",
        panel2: "#0d1422",
        line: "rgba(148,184,214,0.16)",
        mute: "#93a0b5",
        gold: "#39d5ff",
        up: "#3dbe8b",
        down: "#e06a6a",
      },
      fontFamily: {
        sans: ["Segoe UI", "Helvetica Neue", "sans-serif"],
        mono: ["Cascadia Mono", "Consolas", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};

export default config;

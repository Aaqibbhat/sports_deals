import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./app/**/*.{ts,tsx}", "./components/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ink: "#14221c",
        paper: "#f3efe6",
        pine: "#0f6e56",
        clay: "#8a5a00",
        brick: "#8f2d2d",
      },
    },
  },
  plugins: [],
};

export default config;

import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#f3f6ff",
          100: "#e2eaff",
          500: "#315fea",
          600: "#2855db",
          700: "#153ca7",
        },
      },
    },
  },
  plugins: [],
};
export default config;

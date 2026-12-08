/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  darkMode: "class",
  theme: {
    extend: {
      colors: {
        navy: {
          950: "#080d18",
          900: "#0b1220",
          850: "#0f1829",
          800: "#131f34",
          700: "#1c2c48",
        },
        slateink: "#94a3b8",
      },
      fontFamily: {
        sans: [
          "Segoe UI",
          "system-ui",
          "-apple-system",
          "Helvetica Neue",
          "Arial",
          "sans-serif",
        ],
        mono: ["Consolas", "SFMono-Regular", "Menlo", "monospace"],
      },
    },
  },
  plugins: [],
};

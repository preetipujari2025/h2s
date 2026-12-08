/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        brand: {
          50: "#eefbf6",
          100: "#d6f5e9",
          200: "#b0e9d6",
          300: "#7bd6bd",
          400: "#45bb9e",
          500: "#219f84",
          600: "#15806b",
          700: "#136756",
          800: "#135246",
          900: "#11443b",
        },
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
      },
    },
  },
  plugins: [],
};

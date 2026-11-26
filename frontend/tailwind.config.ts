import type { Config } from "tailwindcss";

// Colors resolve to CSS variables defined in src/app/globals.css.
const token = (name: string) => `var(--${name})`;

const config: Config = {
  darkMode: "class",
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        background: token("background"),
        foreground: token("foreground"),
        card: token("card"),
        muted: { DEFAULT: token("muted"), foreground: token("muted-foreground") },
        accent: { DEFAULT: token("accent"), foreground: token("accent-foreground") },
        brand: { DEFAULT: token("brand"), hover: token("brand-hover"), foreground: token("brand-foreground"), subtle: token("brand-subtle") },
        border: token("border"),
        input: token("input"),
        ring: token("ring"),
        success: token("success"),
        warning: token("warning"),
        danger: token("danger"),
        sev: {
          critical: token("sev-critical"),
          high: token("sev-high"),
          medium: token("sev-medium"),
          low: token("sev-low"),
          info: token("sev-info"),
        },
      },
      borderRadius: { sm: "6px", md: "8px", lg: "10px" },
      fontFamily: {
        sans: ["ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "Helvetica", "Arial", "sans-serif"],
        mono: ["ui-monospace", "SF Mono", "Cascadia Code", "Consolas", "monospace"],
      },
      keyframes: { pulse_dot: { "0%,100%": { opacity: "1" }, "50%": { opacity: "0.35" } } },
      animation: { "pulse-dot": "pulse_dot 1.6s ease-in-out infinite" },
    },
  },
  plugins: [],
};

export default config;

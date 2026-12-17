import { defineConfig } from "astro/config";
import react from "@astrojs/react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  output: "static",
  outDir: "../web_dist",
  integrations: [react()],
  vite: {
    plugins: [tailwindcss()],
  },
});

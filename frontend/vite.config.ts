import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  base: './',
  plugins: [react(), {
    name: 'desktop-local-files',
    transformIndexHtml: {
      order: 'post',
      handler: html => html.replace(/ type="module"/g, ' defer').replace(/ crossorigin/g, ''),
    },
  }],
  build: {
    outDir: '../sumiito/static',
    emptyOutDir: true,
    target: 'es2020',
    modulePreload: false,
    cssCodeSplit: false,
    rollupOptions: { output: { format: 'iife', inlineDynamicImports: true } },
  },
})

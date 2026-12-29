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
  }, {
    name: 'desktop-webkit-bridge',
    enforce: 'post',
    generateBundle(_, bundle) {
      const entry = bundle['index.html']
      if (entry?.type !== 'asset' || typeof entry.source !== 'string') this.error('Missing desktop HTML')
      // WebKit applies page CSP to pywebview's injected API constructor.
      // Keep external scripts and inline handlers blocked in both entry points.
      this.emitFile({ type:'asset', fileName:'webkit.html',
        source: entry.source.replace("default-src 'self';", "default-src 'self'; script-src 'self' 'unsafe-eval';") })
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

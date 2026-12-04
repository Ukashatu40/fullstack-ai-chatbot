/// <reference types="vitest/config" />
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In development the API is proxied, so the browser talks to one origin and
// no CORS is involved. Set VITE_API_URL to call a separately hosted API.
const apiTarget = process.env.API_PROXY_TARGET ?? 'http://127.0.0.1:3500'

export default defineConfig({
  plugins: [react()],
  server: {
    port: Number(process.env.PORT ?? 5173),
    proxy: { '/api': { target: apiTarget, changeOrigin: true } },
  },
  build: {
    rollupOptions: {
      output: {
        // Vendor code changes rarely; separate chunks stay cached across app releases.
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined
          if (/highlight\.js|lowlight/.test(id)) return 'highlight'
          if (/react-dom|scheduler|\/react\//.test(id)) return 'react'
          return 'markdown'
        },
      },
    },
  },
  preview: {
    proxy: { '/api': { target: apiTarget, changeOrigin: true } },
  },
  test: {
    environment: 'jsdom',
    globals: true,
    setupFiles: ['./src/test-setup.ts'],
    include: ['src/**/*.test.{ts,tsx}'],
    css: false,
  },
})

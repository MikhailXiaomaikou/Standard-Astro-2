/// <reference types="vitest" />
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const apiUrl = String(process.env.VITE_API_URL || env.VITE_API_URL || '').trim()
  if (command === 'build' && !apiUrl) {
    throw new Error('VITE_API_URL is required for a production frontend build')
  }

  return {
    plugins: [react()],
    server: { host: '127.0.0.1', port: 5220, strictPort: true },
    preview: { host: '127.0.0.1', port: 5220, strictPort: true },
    build: {
      rollupOptions: {
        output: {
          manualChunks: {
            plotly: ['plotly.js-dist-min'],
          },
        },
      },
    },
    test: {
      globals: true,
      environment: 'jsdom',
      setupFiles: ['./src/__tests__/setup.ts'],
      // Playwright runs separately via npm run test:e2e and the frontend-e2e CI job.
      exclude: ['playwright/**', 'node_modules/**', 'dist/**'],
    },
  }
})

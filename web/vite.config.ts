import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'

// The server compares Origin with Host, so the proxy must not replace the browser's Host.
const api = { target: process.env.API_SENTINEL_PROXY ?? 'http://127.0.0.1:8765', changeOrigin: false }

export default defineConfig({
  plugins: [react(), tailwind()],
  server: { host: '127.0.0.1', proxy: { '/api': api } },
  test: {
    include: ['src/**/*.test.ts*'],
    environment: 'jsdom',
    environmentOptions: { jsdom: { url: 'http://127.0.0.1:5173' } },
    setupFiles: ['./src/test/setup.ts'],
  },
})

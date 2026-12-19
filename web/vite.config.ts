import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwind from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwind()],
  server: { host: '127.0.0.1', proxy: { '/api': process.env.API_SENTINEL_PROXY ?? 'http://127.0.0.1:8765' } },
  test: {
    include: ['src/**/*.test.ts*'],
    environment: 'jsdom',
    environmentOptions: { jsdom: { url: 'http://127.0.0.1:5173' } },
    setupFiles: ['./src/test/setup.ts'],
  },
})

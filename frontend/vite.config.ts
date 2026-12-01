import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // ws: the live twin streams over /api/live/stream.
      '/api': { target: 'http://127.0.0.1:8000', ws: true },
    },
  },
})

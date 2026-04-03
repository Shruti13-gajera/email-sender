import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Proxy /api to Flask — no backend code changes required.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:5000',
        changeOrigin: true,
      },
    },
  },
})

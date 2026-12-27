import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// changeOrigin makes the Host header 127.0.0.1, which the backend's TrustedHost check accepts.
const api = { target: 'http://127.0.0.1:8000', changeOrigin: true }

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/health': api, '/contacts': api, '/pipeline': api, '/leads': api },
  },
})

import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// During development, Vite serves React on :5173 and FastAPI runs on :8000.
// The proxy forwards every /api/... request to FastAPI, so the browser sees ONE
// origin (no CORS setup needed). In production FastAPI serves the built app itself.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: { '/api': 'http://localhost:8000' },
  },
})

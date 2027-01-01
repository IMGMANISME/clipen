import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'
import { inRem } from './inRem.ts'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  css: { postcss: { plugins: [inRem] } },
})

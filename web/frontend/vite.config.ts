import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

/**
 * 开发期：`vite` 起 5173，接口反向代理到本机 REST（8001）。
 * 生产：`vite build` 产出 `dist/`，由 web/backend 同源挂到 `/`
 * —— 同源就没有 CORS，也就没有"前端能不能连上后端"这一类配置问题。
 */
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: 'dist',
    emptyOutDir: true,
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8001',
      '/meta': 'http://127.0.0.1:8001',
      '/health': 'http://127.0.0.1:8001',
    },
  },
  test: {
    environment: 'node',
    include: ['src/**/*.test.ts'],
  },
});

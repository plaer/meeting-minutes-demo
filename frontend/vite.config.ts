import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// 前端只写相对路径 /api，开发与预览都走同一条代理
const proxy = {
  '/api': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
  },
}

export default defineConfig({
  plugins: [vue()],
  server: {
    // 局域网可访问
    host: '0.0.0.0',
    // 端口固定，被占用直接失败，避免地址对不上
    port: 5173,
    strictPort: true,
    proxy,
  },
  preview: {
    port: 4173,
    strictPort: true,
    proxy,
  },
  build: {
    // 框架与组件库单独成块：版本不变时浏览器缓存可长期复用，
    // 业务页面每天改也只让页面 chunk 失效。
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return
          if (id.includes('element-plus') || id.includes('@element-plus')) return 'element-plus'
          if (id.includes('vue-router') || id.includes('@vue/') || id.includes('/vue/')) return 'vue'
          return 'vendor'
        },
      },
    },
  },
})

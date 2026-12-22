import { defineConfig, type Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

/*
  The admin center's build: a second entry, separate from the main app.

  admin.html + src/admin/** go to dist-admin, which only the admin container
  serves, on its own host (docs/admin/ADMIN-CENTER.md). The main build
  (vite.config.ts) never sees admin.html, so none of this reaches the bundle
  every visitor downloads.

  The admin backend serves the SPA at `/`, so the page is written out as
  index.html. The main app's public/ folder (service worker, install
  manifest) is deliberately not used: public-admin/ holds only the tab and home-screen icons.
*/

// The admin backend's dev server (python -m admin, port 5001).
const ADMIN_API = 'http://127.0.0.1:5001'

function adminPage(): Plugin {
  return {
    name: 'neural-log-admin-page',
    enforce: 'post',
    // Dev: `/` is the admin page.
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        const request = req as { url?: string }
        if (request.url === '/' || request.url?.startsWith('/?')) request.url = '/admin.html'
        next()
      })
    },
    generateBundle(_options, bundle) {
      const page = bundle['admin.html']
      if (page) page.fileName = 'index.html'
    },
  }
}

export default defineConfig({
  base: '/',
  plugins: [react(), tailwindcss(), adminPage()],
  publicDir: 'public-admin',
  server: {
    port: 5174,
    strictPort: true,
    proxy: {
      '/api': { target: ADMIN_API, changeOrigin: false },
    },
  },
  preview: {
    port: 4174,
  },
  build: {
    outDir: 'dist-admin',
    emptyOutDir: true,
    rollupOptions: {
      input: 'admin.html',
    },
  },
})

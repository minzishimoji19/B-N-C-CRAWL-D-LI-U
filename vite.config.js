import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const trailerPath = path.resolve(__dirname, 'public/videos/trailer.mp4');

function localTrailerStatusPlugin() {
  return {
    name: 'local-trailer-status',
    configureServer(server) {
      server.middlewares.use('/__cinema_video_status', (_req, res) => {
        res.setHeader('Content-Type', 'application/json');
        res.end(JSON.stringify({ exists: fs.existsSync(trailerPath) }));
      });
    },
  };
}

const ALLOWED_IMAGE_HOSTS = new Set(['static-cgv.vncdn.vn', 'www.cgv.vn']);
const imageProxyCache = new Map();
const MAX_IMAGE_CACHE_ENTRIES = 100;

async function fetchUpstreamImage(targetUrl) {
  const res = await fetch(targetUrl, {
    headers: {
      'User-Agent':
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36',
      Accept: 'image/avif,image/webp,image/apng,image/*,*/*;q=0.8',
      'Accept-Language': 'vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7',
    },
    redirect: 'follow',
  });

  const contentType = (res.headers.get('content-type') || '').toLowerCase();
  if (!res.ok || !contentType.startsWith('image/')) {
    return null;
  }

  const buffer = Buffer.from(await res.arrayBuffer());
  if (buffer.length === 0) return null;
  return { buffer, contentType };
}

function cgvImageProxyPlugin() {
  return {
    name: 'cgv-image-proxy',
    configureServer(server) {
      server.middlewares.use('/__img_proxy', async (req, res) => {
        try {
          const parsedReq = new URL(req.url || '/', 'http://127.0.0.1');
          const rawTarget = parsedReq.searchParams.get('url');
          if (!rawTarget) {
            res.statusCode = 400;
            res.end('Missing url parameter');
            return;
          }

          let targetUrl;
          try {
            targetUrl = new URL(rawTarget);
          } catch {
            res.statusCode = 400;
            res.end('Invalid url parameter');
            return;
          }

          if (
            (targetUrl.protocol !== 'https:' && targetUrl.protocol !== 'http:') ||
            !ALLOWED_IMAGE_HOSTS.has(targetUrl.hostname)
          ) {
            res.statusCode = 400;
            res.end('Host not allowed');
            return;
          }

          const cacheKey = targetUrl.toString();
          if (imageProxyCache.has(cacheKey)) {
            const cached = imageProxyCache.get(cacheKey);
            res.statusCode = 200;
            res.setHeader('Content-Type', cached.contentType);
            res.setHeader('Cache-Control', 'public, max-age=86400');
            res.end(cached.buffer);
            return;
          }

          let imageData = await fetchUpstreamImage(cacheKey);
          if (!imageData && targetUrl.hostname === 'static-cgv.vncdn.vn') {
            const mirrorUrl = `https://www.cgv.vn${targetUrl.pathname}${targetUrl.search}`;
            imageData = await fetchUpstreamImage(mirrorUrl);
          }

          if (!imageData) {
            res.statusCode = 502;
            res.end('Upstream did not return an image');
            return;
          }

          if (imageProxyCache.size >= MAX_IMAGE_CACHE_ENTRIES) {
            const oldestKey = imageProxyCache.keys().next().value;
            imageProxyCache.delete(oldestKey);
          }
          imageProxyCache.set(cacheKey, imageData);

          res.statusCode = 200;
          res.setHeader('Content-Type', imageData.contentType);
          res.setHeader('Cache-Control', 'public, max-age=86400');
          res.end(imageData.buffer);
        } catch {
          res.statusCode = 502;
          res.end('Image proxy error');
        }
      });
    },
  };
}

export default defineConfig({
  plugins: [react(), localTrailerStatusPlugin(), cgvImageProxyPlugin()],
  define: {
    __HAS_LOCAL_TRAILER__: JSON.stringify(fs.existsSync(trailerPath)),
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});

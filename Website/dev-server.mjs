// Local preview server for the Stage Tour Definitive Edition site.
// Serves Website/public and fakes the /download route from Installer/dist.
// Usage: node Website/dev-server.mjs   (PORT=8787 by default)

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.join(here, 'public');
const installer = path.join(here, '..', 'Installer', 'dist', 'StageTourDefinitiveEdition-Setup.exe');
const installerName = 'StageTourDefinitiveEdition-Setup.exe';
const port = Number(process.env.PORT) || 8787;
const host = '127.0.0.1';

const types = {
  '.html': 'text/html; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
  '.webp': 'image/webp',
  '.jpg': 'image/jpeg',
  '.svg': 'image/svg+xml',
  '.woff2': 'font/woff2',
  '.ico': 'image/x-icon',
};

function sendFile(res, file, headers = {}) {
  const stat = fs.statSync(file);
  res.writeHead(200, {
    'content-type': types[path.extname(file).toLowerCase()] || 'application/octet-stream',
    'content-length': stat.size,
    'cache-control': 'no-cache',
    ...headers,
  });
  fs.createReadStream(file).pipe(res);
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, `http://${host}:${port}`);
  if (url.pathname === '/health') {
    res.writeHead(200, { 'content-type': 'text/plain' });
    res.end('ok');
    return;
  }

  if (url.pathname === '/download' || url.pathname === '/download/') {
    if (req.method !== 'GET' && req.method !== 'HEAD') {
      res.writeHead(405, { allow: 'GET, HEAD' });
      res.end('Method not allowed');
      return;
    }
    if (!fs.existsSync(installer)) {
      res.writeHead(404, { 'content-type': 'text/plain' });
      res.end('Installer not built yet.');
      return;
    }
    const stat = fs.statSync(installer);
    const headers = {
      'content-Type': 'application/octet-stream',
      'content-disposition': `attachment; filename="${installerName}"`,
      'content-length': stat.size,
      'cache-control': 'no-store',
      'accept-ranges': 'bytes',
    };
    const range = req.headers.range;
    if (range) {
      const match = /^bytes=(\d+)-(\d*)$/.exec(range);
      if (match) {
        const start = Number(match[1]);
        const end = match[2] ? Math.min(Number(match[2]), stat.size - 1) : stat.size - 1;
        if (start > end || start >= stat.size) {
          res.writeHead(416, { 'content-range': `bytes */${stat.size}` });
          res.end();
          return;
        }
        res.writeHead(206, {
          ...headers,
          'content-length': end - start + 1,
          'content-range': `bytes ${start}-${end}/${stat.size}`,
        });
        if (req.method === 'HEAD') { res.end(); return; }
        fs.createReadStream(installer, { start, end }).pipe(res);
        return;
      }
    }
    res.writeHead(200, headers);
    if (req.method === 'HEAD') { res.end(); return; }
    fs.createReadStream(installer).pipe(res);
    return;
  }

  let rel = decodeURIComponent(url.pathname);
  if (rel === '/') rel = '/index.html';
  // Match the live site: Cloudflare serves disclaimer.html at /disclaimer.
  if (rel === '/disclaimer' || rel === '/disclaimer/') rel = '/disclaimer.html';
  const target = path.resolve(root, `.${rel}`);
  if (!target.startsWith(root + path.sep) && target !== root) {
    res.writeHead(403);
    res.end('Forbidden');
    return;
  }
  if (!fs.existsSync(target) || !fs.statSync(target).isFile()) {
    res.writeHead(404, { 'content-type': 'text/plain' });
    res.end('Not found');
    return;
  }
  sendFile(res, target);
});

server.listen(port, host, () => {
  console.log(`Stage Tour Definitive Edition preview: http://${host}:${port}`);
  console.log(`Download route: http://${host}:${port}/download`);
});

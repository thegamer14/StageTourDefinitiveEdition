// Stage Tour Definitive Edition — site worker.
// Serves the static site, plus /download from the FILES R2 bucket.

const INSTALLER_KEY = 'StageTourDefinitiveEdition-Setup.exe';
const INSTALLER_NAME = 'StageTourDefinitiveEdition-Setup.exe';

function downloadHeaders(object, size) {
  const headers = new Headers();
  headers.set('content-type', 'application/octet-stream');
  headers.set('content-disposition', `attachment; filename="${INSTALLER_NAME}"`);
  headers.set('content-length', String(size));
  headers.set('cache-control', 'public, max-age=3600');
  headers.set('x-content-type-options', 'nosniff');
  if (object && object.httpEtag) headers.set('etag', object.httpEtag);
  return headers;
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);

    if (url.pathname === '/download' || url.pathname === '/download/') {
      if (request.method !== 'GET' && request.method !== 'HEAD') {
        return new Response('Method not allowed', {
          status: 405,
          headers: { allow: 'GET, HEAD', 'content-type': 'text/plain; charset=utf-8' },
        });
      }

      if (!env.FILES) {
        return new Response('The download is not configured yet.', {
          status: 503,
          headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' },
        });
      }

      let object = null;
      try {
        object = await env.FILES.get(INSTALLER_KEY);
      } catch (error) {
        return new Response('The download is not available right now.', {
          status: 503,
          headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' },
        });
      }

      if (!object) {
        return new Response('The installer is not available yet.', {
          status: 404,
          headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' },
        });
      }

      const headers = downloadHeaders(object, object.size);

      // Support a simple single-range request, so a paused download can resume
      // and HEAD probes work without sending the file body twice.
      const range = request.headers.get('range');
      if (range) {
        const match = /^bytes=(\d*)-(\d*)$/.exec(range.trim());
        if (match) {
          const total = object.size;
          let start = match[1] === '' ? null : Number(match[1]);
          let end = match[2] === '' ? null : Number(match[2]);
          if (start === null && end !== null) {
            start = Math.max(0, total - end);
            end = total - 1;
          } else if (start !== null) {
            if (end === null || end >= total) end = total - 1;
          }
          if (start === null || Number.isNaN(start) || Number.isNaN(end) || start > end || start >= total) {
            const invalid = new Headers();
            invalid.set('content-range', `bytes */${total}`);
            invalid.set('accept-ranges', 'bytes');
            return new Response('Range not satisfiable', { status: 416, headers: invalid });
          }
          const length = end - start + 1;
          const sliced = await env.FILES.get(INSTALLER_KEY, { range: { offset: start, length } });
          const partial = downloadHeaders(object, length);
          partial.set('content-range', `bytes ${start}-${end}/${total}`);
          partial.set('accept-ranges', 'bytes');
          return new Response(request.method === 'HEAD' || !sliced ? null : sliced.body, {
            status: 206,
            headers: partial,
          });
        }
      }

      headers.set('accept-ranges', 'bytes');
      return new Response(request.method === 'HEAD' ? null : object.body, {
        status: 200,
        headers,
      });
    }

    if (url.pathname === '/health') {
      return new Response('ok', {
        headers: { 'content-type': 'text/plain; charset=utf-8', 'cache-control': 'no-store' },
      });
    }

    return env.ASSETS.fetch(request);
  },
};

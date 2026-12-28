const CACHE = 'trio-v2';
const SHELL = ['./', './index.html', './manifest.json', './icon-192.png', './icon-512.png'];

// Las apps y sus datos se piden con ?r=… o ?t=… para tener siempre lo último.
// Se guarda una sola copia de cada archivo: la más reciente.
function clave(req) {
  const url = new URL(req.url);
  return url.origin === location.origin ? url.origin + url.pathname : req;
}

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(recogerAntiguas().catch(() => {}).then(() => self.clients.claim()));
});

// Al estrenar versión: pasa la última copia de cada archivo, para que todo siga abriendo
// sin conexión, y borra las repetidas. Solo toca las cachés de este portal.
async function recogerAntiguas() {
  const nueva = await caches.open(CACHE);
  for (const nombre of await caches.keys()) {
    if (!nombre.startsWith('trio-') || nombre === CACHE) continue;
    const vieja = await caches.open(nombre);
    const ultima = new Map();
    for (const req of await vieja.keys()) {
      const res = await vieja.match(req);
      if (!res) continue;
      const k = clave(req), id = k.url || k;
      const fecha = Date.parse(res.headers.get('date')) || 0;
      if (!ultima.has(id) || fecha >= ultima.get(id).fecha) ultima.set(id, { k, res, fecha });
    }
    for (const { k, res } of ultima.values()) {
      if (!(await nueva.match(k))) await nueva.put(k, res);
    }
    await caches.delete(nombre);
  }
}

// Estrategia: RED PRIMERO. Si hay internet, siempre la versión nueva.
// Si no hay internet, se sirve la última copia guardada (funciona offline).
self.addEventListener('fetch', e => {
  if (e.request.method !== 'GET') return;
  const url = new URL(e.request.url);
  if (url.origin !== location.origin && !url.hostname.includes('unpkg.com') && !url.hostname.includes('fonts.g') && !url.hostname.includes('tailwindcss.com')) return;
  const k = clave(e.request);
  e.respondWith(
    fetch(e.request).then(res => {
      if (res && res.ok) {
        const copy = res.clone();
        e.waitUntil(caches.open(CACHE).then(c => c.put(k, copy)).catch(() => {}));
      }
      return res;
    }).catch(() => caches.match(k).then(r => r || caches.match(e.request, { ignoreSearch: true })))
  );
});

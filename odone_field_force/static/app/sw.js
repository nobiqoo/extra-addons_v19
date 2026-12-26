/* Service worker de la app de fuerza de campo.
 *
 * Odoo lo entrega en /ff/app/sw.js y reemplaza la versión y la lista de archivos: cuando
 * cambia cualquier archivo de la app cambia este script, el navegador instala el nuevo y
 * la app se actualiza en la siguiente apertura.
 *
 * Solo guarda la app (HTML, JS, CSS, íconos). Los datos viajan por la API y nunca se
 * responden desde caché: sin red, la app trabaja con su base local.
 */
const VERSION = '__VERSION__';
const CACHE = 'ff-app-' + VERSION;
const ASSETS = "__ASSETS__";

self.addEventListener('install', (event) => {
    event.waitUntil((async () => {
        const cache = await caches.open(CACHE);
        await cache.addAll(ASSETS.map((url) => new Request(url, { cache: 'reload' })));
        await self.skipWaiting();
    })());
});

self.addEventListener('activate', (event) => {
    event.waitUntil((async () => {
        const names = await caches.keys();
        await Promise.all(names.filter((name) => name.startsWith('ff-app-') && name !== CACHE)
            .map((name) => caches.delete(name)));
        await self.clients.claim();
    })());
});

self.addEventListener('fetch', (event) => {
    const request = event.request;
    if (request.method !== 'GET') {
        return;
    }
    const url = new URL(request.url);
    if (url.origin !== self.location.origin || url.pathname.startsWith('/ff/api/')) {
        return;
    }
    const isShell = request.mode === 'navigate' && url.pathname.replace(/\/$/, '') === '/ff/app';
    const key = isShell ? '/ff/app' : url.pathname;
    if (!isShell && !ASSETS.includes(key)) {
        return;
    }
    event.respondWith((async () => {
        const cache = await caches.open(CACHE);
        const cached = await cache.match(key);
        if (cached) {
            return cached;
        }
        const response = await fetch(request);
        if (response.ok) {
            cache.put(key, response.clone());
        }
        return response;
    })());
});

self.addEventListener('message', (event) => {
    if (event.data === 'version') {
        event.source.postMessage({ version: VERSION });
    }
});

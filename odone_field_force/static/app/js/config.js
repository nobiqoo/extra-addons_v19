/* Dónde corre la app y contra qué Odoo habla.
 *
 * - Web (PWA): Odoo sirve la app en /ff/app, así que la API está en el mismo sitio.
 * - Empaquetada (Android / iOS con Capacitor): los archivos van dentro de la app y el
 *   servidor de Odoo se configura. El empaquetado deja un valor inicial en window.FF_BUILD
 *   y la persona lo puede cambiar en la pantalla de ingreso.
 */
const build = window.FF_BUILD || {};
const SERVER_KEY = 'ff_server';

export const isNative = Boolean(
    window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform());

/* Compilación de pruebas: permite servidores http (red local o emulador). */
export const isDevBuild = Boolean(build.dev);

export const appVersion = build.version || document.body.dataset.version || '';

/* Número de versión de Android (versionCode) de esta compilación; 0 en la web. */
export const buildCode = Number(build.code) || 0;

/* 'android', 'ios' o 'web'. */
export const platform = isNative && window.Capacitor.getPlatform ? window.Capacitor.getPlatform() : 'web';

function stored() {
    try {
        return localStorage.getItem(SERVER_KEY) || '';
    } catch (error) {
        return '';
    }
}

/* URL base de Odoo, sin barra final. Vacía en la web: mismo origen. */
export function getServer() {
    if (!isNative) {
        return '';
    }
    return stored() || build.server || '';
}

/* Valida y guarda el servidor. Devuelve la URL normalizada o lanza un Error legible. */
export function setServer(value) {
    let url = (value || '').trim().replace(/\/+$/, '');
    if (!url) {
        throw new Error('Escriba la dirección del servidor de Odoo.');
    }
    if (!/^https?:\/\//i.test(url)) {
        url = 'https://' + url;
    }
    let parsed;
    try {
        parsed = new URL(url);
    } catch (error) {
        throw new Error('La dirección del servidor no es válida.');
    }
    if (parsed.protocol !== 'https:' && !isDevBuild) {
        throw new Error('El servidor debe usar https.');
    }
    url = parsed.origin;
    try {
        localStorage.setItem(SERVER_KEY, url);
    } catch (error) {
        // Sin almacenamiento local se usa el valor del empaquetado.
    }
    return url;
}

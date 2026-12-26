/* Cliente de la API REST de Odoo (/ff/api/v1). */
import { getServer, isNative } from './config.js';

const BASE = '/ff/api/v1';
const REQUEST_TIMEOUT_MS = 25000;
const PHOTO_TIMEOUT_MS = 90000;

export class ApiError extends Error {
    constructor(status, code, message) {
        super(message);
        this.status = status;   // 0 = sin conexión
        this.code = code;
    }
    get offline() {
        return this.status === 0;
    }
    /* La sesión ya no sirve: hay que volver a iniciar sesión. */
    get authFailed() {
        return this.status === 401 || this.status === 403;
    }
}

export async function api(method, path, { token, json, form, etag } = {}) {
    const headers = {};
    if (token) {
        headers.Authorization = 'Bearer ' + token;
    }
    if (isNative && !getServer()) {
        throw new ApiError(0, 'no_server', 'Falta configurar el servidor de Odoo.');
    }
    // La huella va como parámetro y no como cabecera If-None-Match: así la petición
    // desde la app empaquetada (otro origen) no necesita permisos adicionales.
    const query = etag ? '?etag=' + encodeURIComponent(etag) : '';
    let body;
    if (json !== undefined) {
        headers['Content-Type'] = 'application/json';
        body = JSON.stringify(json);
    } else if (form) {
        body = form;
    }
    // Tiempo límite: en una red mala una petición puede quedarse colgada sin fallar, y eso
    // dejaría la sincronización detenida. Las fotos tienen más margen porque pesan más.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), form ? PHOTO_TIMEOUT_MS : REQUEST_TIMEOUT_MS);
    let response;
    let data = null;
    try {
        response = await fetch(getServer() + BASE + path + query, {
            method, headers, body, credentials: 'omit', cache: 'no-store', signal: controller.signal,
        });
        if (response.status === 304) {
            return null;
        }
        try {
            data = await response.json();
        } catch (error) {
            if (controller.signal.aborted) {
                throw error;
            }
            data = null;
        }
    } catch (error) {
        throw new ApiError(0, 'offline', controller.signal.aborted
            ? 'El servidor no respondió a tiempo.'
            : 'Sin conexión con el servidor.');
    } finally {
        clearTimeout(timer);
    }
    if (data && data.unchanged) {
        return null;   // nada cambió desde la última descarga
    }
    if (!response.ok) {
        const message = (data && data.message) || ('El servidor respondió con el error ' + response.status + '.');
        throw new ApiError(response.status, (data && data.code) || 'error', message);
    }
    return data;
}

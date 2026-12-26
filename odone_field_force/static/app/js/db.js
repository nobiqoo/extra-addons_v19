/* Base local (IndexedDB).
 *
 *   kv      datos sueltos por clave: sesión, jornada descargada, jornada de trabajo abierta…
 *   queue   registros pendientes de enviar a Odoo, en el orden en que se crearon
 *   photos  fotos pendientes de subir (el archivo va aquí; en `drafts` solo la miniatura)
 *   drafts  lo que la persona lleva registrado de cada visita
 */
const DB_NAME = 'ff_app';
const DB_VERSION = 1;

let opening = null;

function open() {
    if (!opening) {
        opening = new Promise((resolve, reject) => {
            const request = indexedDB.open(DB_NAME, DB_VERSION);
            request.onupgradeneeded = () => {
                const database = request.result;
                if (!database.objectStoreNames.contains('kv')) {
                    database.createObjectStore('kv');
                }
                if (!database.objectStoreNames.contains('queue')) {
                    database.createObjectStore('queue', { keyPath: 'seq', autoIncrement: true });
                }
                if (!database.objectStoreNames.contains('photos')) {
                    database.createObjectStore('photos', { keyPath: 'uuid' });
                }
                if (!database.objectStoreNames.contains('drafts')) {
                    database.createObjectStore('drafts', { keyPath: 'visit_id' });
                }
            };
            request.onsuccess = () => resolve(request.result);
            request.onerror = () => reject(request.error);
        });
    }
    return opening;
}

async function run(store, mode, action) {
    const database = await open();
    return new Promise((resolve, reject) => {
        const transaction = database.transaction(store, mode);
        const request = action(transaction.objectStore(store));
        let result;
        if (request) {
            request.onsuccess = () => { result = request.result; };
        }
        transaction.oncomplete = () => resolve(result);
        transaction.onerror = () => reject(transaction.error);
        transaction.onabort = () => reject(transaction.error);
    });
}

export const db = {
    get: (store, key) => run(store, 'readonly', (s) => s.get(key)),
    all: (store) => run(store, 'readonly', (s) => s.getAll()),
    put: (store, value, key) => run(store, 'readwrite', (s) => (key === undefined ? s.put(value) : s.put(value, key))),
    add: (store, value) => run(store, 'readwrite', (s) => s.add(value)),
    del: (store, key) => run(store, 'readwrite', (s) => s.delete(key)),
    clear: (store) => run(store, 'readwrite', (s) => s.clear()),
    kvGet: (key) => run('kv', 'readonly', (s) => s.get(key)),
    kvSet: (key, value) => run('kv', 'readwrite', (s) => s.put(value, key)),
    kvDel: (key) => run('kv', 'readwrite', (s) => s.delete(key)),
};

/* Pide al navegador que no borre la base local si le falta espacio. */
export async function requestPersistence() {
    try {
        if (navigator.storage && navigator.storage.persist) {
            await navigator.storage.persist();
        }
    } catch (error) {
        // No es crítico: la app funciona igual.
    }
}

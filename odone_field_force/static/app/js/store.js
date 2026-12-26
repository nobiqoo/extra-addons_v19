/* Estado de la app, base local y sincronización con Odoo.
 *
 * Regla de oro: todo lo que la persona registra se guarda primero en el teléfono (cola en
 * IndexedDB) y se envía a Odoo cuando hay red, en el orden en que ocurrió. Nada depende de
 * tener conexión en el momento del registro.
 */
import { api, ApiError } from './api.js';
import { buildCode, getServer, platform } from './config.js';
import { db, requestPersistence } from './db.js';

const { reactive } = owl;

const PUSH_BATCH = 50;
const SYNC_EVERY_MS = 60000;

export const state = reactive({
    screen: 'loading',          // loading | login | consent | home | visit | sync
    online: navigator.onLine,
    session: null,              // { token, document, profile, loginAt, lastOnlineAt }
    loginMessage: '',
    profile: null,
    config: {},
    visits: [],
    pdvs: {},
    products: [],
    checklists: {},
    reasons: [],
    workday: null,              // { uuid, date, start_time, local }
    drafts: {},                 // visit_id -> lo registrado de la visita
    queue: [],                  // registros por enviar
    photoQueue: [],             // fotos por subir (sin el archivo)
    etag: null,
    lastSync: null,
    localConsent: null,
    syncing: false,
    syncError: '',
    currentVisitId: null,
    position: null,             // última ubicación conocida, para mostrar distancias
    toast: null,
    update: null,               // versión más nueva de la app Android publicada en Odoo, si la hay
    androidOffer: null,         // versión web: app Android disponible para instalar, si la hay
});

// ---------------------------------------------------------------------------
// Utilidades
// ---------------------------------------------------------------------------
export function uuid() {
    if (crypto.randomUUID) {
        return crypto.randomUUID();
    }
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 0x0f) | 0x40;
    bytes[8] = (bytes[8] & 0x3f) | 0x80;
    const hex = [...bytes].map((value) => value.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

export function nowIso() {
    return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

export function todayStr(date = new Date()) {
    const pad = (value) => String(value).padStart(2, '0');
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export function formatTime(iso) {
    if (!iso) {
        return '';
    }
    return new Date(iso).toLocaleTimeString('es-CO', { hour: '2-digit', minute: '2-digit' });
}

export function formatDateTime(iso) {
    if (!iso) {
        return '';
    }
    return new Date(iso).toLocaleString('es-CO', {
        day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit',
    });
}

export function formatDay(dateStr) {
    const [year, month, day] = dateStr.split('-').map(Number);
    const text = new Date(year, month - 1, day).toLocaleDateString('es-CO', {
        weekday: 'long', day: 'numeric', month: 'long',
    });
    return text.charAt(0).toUpperCase() + text.slice(1);
}

function plain(value) {
    return JSON.parse(JSON.stringify(value));
}

let toastTimer = null;
export function toast(message, kind = 'info') {
    state.toast = { message, kind };
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { state.toast = null; }, 4000);
}

// ---------------------------------------------------------------------------
// Botón Atrás del teléfono (app empaquetada)
// ---------------------------------------------------------------------------
const backHandlers = [];

/* Registra qué hace «Atrás» mientras un componente está en pantalla. Devuelve cómo quitarlo. */
export function pushBack(handler) {
    backHandlers.push(handler);
    return () => {
        const index = backHandlers.lastIndexOf(handler);
        if (index >= 0) {
            backHandlers.splice(index, 1);
        }
    };
}

/* Ejecuta el «Atrás» del componente más reciente. Falso si no hay a dónde volver. */
export function handleBack() {
    const handler = backHandlers[backHandlers.length - 1];
    if (!handler) {
        return false;
    }
    handler();
    return true;
}

// ---------------------------------------------------------------------------
// Lectura del estado
// ---------------------------------------------------------------------------
/* Los lectores reciben el estado suscrito del componente (`useState(state)`) para que la
 * pantalla se redibuje cuando cambian los datos; sin argumento leen el estado global. */

/* Visitas descargadas más las que la persona tiene en curso y ya no vienen de Odoo. */
export function allVisits(s = state) {
    const ids = new Set(s.visits.map((visit) => visit.id));
    const extra = Object.values(s.drafts)
        .filter((draft) => !ids.has(draft.visit_id) && draft.visit)
        .map((draft) => draft.visit);
    return [...s.visits, ...extra];
}

export function getVisit(visitId, s = state) {
    return allVisits(s).find((visit) => visit.id === visitId) || null;
}

export function getPdv(visit, s = state) {
    const draft = s.drafts[visit.id];
    return s.pdvs[visit.partner_id] || (draft && draft.pdv) || { id: visit.partner_id, name: 'Punto de venta' };
}

/* El estado que ve la persona: lo que registró en el teléfono manda sobre lo descargado. */
export function visitState(visit, s = state) {
    const draft = s.drafts[visit.id];
    return draft ? draft.state : visit.state;
}

export function openVisit(s = state) {
    return allVisits(s).find((visit) => visitState(visit, s) === 'in_progress') || null;
}

export function pendingCount(s = state) {
    return s.queue.filter((item) => item.status === 'pending').length
        + s.photoQueue.filter((photo) => photo.status === 'pending').length;
}

export function rejectedItems(s = state) {
    return [
        ...s.queue.filter((item) => item.status === 'rejected'),
        ...s.photoQueue.filter((photo) => photo.status === 'rejected').map((photo) => ({ ...photo, type: 'photo' })),
    ];
}

export function consentNeeded() {
    const version = state.config.policy_version;
    return Boolean(version) && !state.config.consent_ok && state.localConsent !== version;
}

function hasPending(types) {
    return state.queue.some((item) => item.status === 'pending' && types.includes(item.type));
}

function visitHasPending(visitId) {
    return state.queue.some((item) => item.status === 'pending' && item.data && item.data.visit_id === visitId)
        || state.photoQueue.some((photo) => photo.status === 'pending' && photo.visit_id === visitId);
}

// ---------------------------------------------------------------------------
// Arranque y sesión
// ---------------------------------------------------------------------------
export async function init() {
    await requestPersistence();
    const [session, snapshot, workday, localConsent, lastSync, queue, photos, drafts] = await Promise.all([
        db.kvGet('session'), db.kvGet('snapshot'), db.kvGet('workday'), db.kvGet('localConsent'),
        db.kvGet('lastSync'), db.all('queue'), db.all('photos'), db.all('drafts'),
    ]);
    state.queue = queue || [];
    state.photoQueue = (photos || []).map(({ blob, ...meta }) => meta);
    for (const draft of drafts || []) {
        state.drafts[draft.visit_id] = draft;
    }
    state.localConsent = localConsent || null;
    state.lastSync = lastSync || null;
    if (snapshot) {
        applySnapshot(snapshot, false);
    }
    state.workday = workday || state.workday;
    state.session = session || null;

    window.addEventListener('online', () => { state.online = true; sync(); });
    window.addEventListener('offline', () => { state.online = false; });
    document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
            sync();
        }
    });
    setInterval(() => sync(), SYNC_EVERY_MS);

    if (!state.session || !state.session.token) {
        state.screen = 'login';
        return;
    }
    const sessionDays = state.config.session_days || 7;
    const age = Date.now() - (state.session.lastOnlineAt || 0);
    if (age > sessionDays * 86400000) {
        // La sesión sin conexión venció: solo se renueva hablando con Odoo.
        try {
            await pull();
            await touchSession();
        } catch (error) {
            state.loginMessage = error instanceof ApiError && !error.offline
                ? error.message
                : `Pasaron más de ${sessionDays} días sin conexión. Conéctese e inicie sesión de nuevo.`;
            state.screen = 'login';
            return;
        }
    }
    enterApp();
}

function enterApp() {
    state.screen = consentNeeded() ? 'consent' : 'home';
    sync();
}

async function touchSession() {
    if (state.session) {
        state.session.lastOnlineAt = Date.now();
        await db.kvSet('session', plain(state.session));
    }
}

export async function login(documentNumber, pin) {
    documentNumber = (documentNumber || '').trim();
    const owner = await db.kvGet('owner');
    const pendingOfOther = owner && owner !== documentNumber && (state.queue.length || state.photoQueue.length);
    if (pendingOfOther) {
        throw new Error('Este teléfono tiene registros sin sincronizar de otra persona. '
            + 'Esa persona debe iniciar sesión y sincronizar antes de cambiar de usuario.');
    }
    const result = await api('POST', '/auth/login', {
        json: { document: documentNumber, pin, device: deviceName() },
    });
    if (owner && owner !== documentNumber) {
        await wipeLocalData();
    }
    state.session = {
        token: result.token,
        document: documentNumber,
        profile: result.profile,
        loginAt: Date.now(),
        lastOnlineAt: Date.now(),
    };
    state.loginMessage = '';
    await db.kvSet('session', plain(state.session));
    await db.kvSet('owner', documentNumber);
    state.etag = null;
    await pull();
    enterApp();
}

export async function logout() {
    if (pendingCount()) {
        throw new Error('Tiene registros sin sincronizar. Conéctese y sincronice antes de cerrar sesión.');
    }
    try {
        await api('POST', '/auth/logout', { token: state.session && state.session.token });
    } catch (error) {
        // Sin red igual se cierra la sesión en el teléfono.
    }
    state.session = null;
    await db.kvDel('session');
    state.screen = 'login';
}

async function wipeLocalData() {
    await Promise.all([db.clear('queue'), db.clear('photos'), db.clear('drafts'),
        db.kvDel('snapshot'), db.kvDel('workday'), db.kvDel('localConsent'), db.kvDel('lastSync')]);
    Object.assign(state, {
        visits: [], pdvs: {}, products: [], checklists: {}, reasons: [], workday: null, drafts: {},
        queue: [], photoQueue: [], etag: null, lastSync: null, localConsent: null, config: {}, profile: null,
    });
}

function deviceName() {
    const agent = navigator.userAgent || '';
    const match = agent.match(/\(([^)]+)\)/);
    return (match ? match[1] : agent).slice(0, 100);
}

async function sessionRejected(error) {
    // Odoo ya no acepta el token: se pide iniciar sesión. La cola pendiente se conserva.
    state.session = null;
    await db.kvDel('session');
    state.loginMessage = error.message;
    state.screen = 'login';
}

// ---------------------------------------------------------------------------
// Sincronización
// ---------------------------------------------------------------------------
function applySnapshot(snapshot, cleanDrafts = true) {
    state.profile = snapshot.profile;
    state.config = snapshot.config || {};
    state.visits = snapshot.visits || [];
    state.pdvs = Object.fromEntries((snapshot.pdvs || []).map((pdv) => [pdv.id, pdv]));
    state.products = snapshot.products || [];
    state.checklists = Object.fromEntries((snapshot.checklists || []).map((item) => [item.id, item]));
    state.reasons = snapshot.reasons || [];
    state.etag = snapshot.etag || null;
    // App Android instalada: avisa si en Odoo hay publicada una versión con número mayor.
    const published = state.config.android;
    state.update = platform === 'android' && published && published.code > buildCode
        ? { version: published.version }
        : null;
    // En la versión web se ofrece instalar la app (en iPhone no: allá no se puede instalar un APK).
    const apple = /iPhone|iPad|iPod/i.test(navigator.userAgent || '');
    state.androidOffer = platform === 'web' && published && !apple ? { version: published.version } : null;
    if (!hasPending(['workday_start', 'workday_end'])) {
        state.workday = snapshot.workday || null;
        db.kvSet('workday', plain(state.workday));
    }
    if (cleanDrafts) {
        cleanupDrafts();
    }
}

/* Borra lo local de las visitas que Odoo ya tiene completas. */
function cleanupDrafts() {
    const serverVisits = Object.fromEntries(state.visits.map((visit) => [visit.id, visit]));
    for (const draft of Object.values(state.drafts)) {
        if (visitHasPending(draft.visit_id)) {
            continue;
        }
        const server = serverVisits[draft.visit_id];
        const closedLocally = draft.state === 'done' || draft.state === 'not_done';
        const closedInOdoo = !server || ['done', 'not_done', 'cancelled'].includes(server.state);
        if (closedLocally || closedInOdoo) {
            delete state.drafts[draft.visit_id];
            db.del('drafts', draft.visit_id);
        }
    }
}

async function pull() {
    const token = state.session && state.session.token;
    const snapshot = await api('GET', '/sync/pull', { token, etag: state.etag });
    if (snapshot) {
        await db.kvSet('snapshot', snapshot);
        applySnapshot(snapshot);
    } else {
        cleanupDrafts();
    }
}

async function pushQueue() {
    const token = state.session.token;
    for (;;) {
        const batch = state.queue.filter((item) => item.status === 'pending').slice(0, PUSH_BATCH);
        if (!batch.length) {
            return;
        }
        const response = await api('POST', '/sync/push', {
            token,
            json: {
                sent_at: nowIso(),
                records: batch.map(({ uuid: id, type, time, data }) => ({ uuid: id, type, time, data })),
            },
        });
        const results = Object.fromEntries((response.results || []).map((result) => [result.uuid, result]));
        let progressed = false;
        for (const item of batch) {
            const result = results[item.uuid];
            if (!result) {
                continue;
            }
            progressed = true;
            if (result.status === 'rejected') {
                item.status = 'rejected';
                item.error = result.message || 'Odoo rechazó el registro.';
                await db.put('queue', plain(item));
                if (item.type === 'checkin' && state.drafts[item.data.visit_id]) {
                    // Sin check-in aceptado la visita no puede seguir: se devuelve a su estado en Odoo.
                    delete state.drafts[item.data.visit_id];
                    await db.del('drafts', item.data.visit_id);
                    toast('Odoo rechazó el check-in: ' + item.error, 'danger');
                }
            } else {
                await db.del('queue', item.seq);
                state.queue.splice(state.queue.indexOf(item), 1);
            }
        }
        if (!progressed) {
            return;
        }
    }
}

async function pushPhotos() {
    const token = state.session.token;
    for (const meta of state.photoQueue.filter((photo) => photo.status === 'pending')) {
        const stored = await db.get('photos', meta.uuid);
        if (!stored || !stored.blob) {
            state.photoQueue.splice(state.photoQueue.indexOf(meta), 1);
            await db.del('photos', meta.uuid);
            continue;
        }
        const form = new FormData();
        form.append('uuid', meta.uuid);
        form.append('visit_id', meta.visit_id);
        form.append('stage', meta.stage);
        form.append('taken_at', meta.taken_at || '');
        if (meta.lat !== null && meta.lat !== undefined) {
            form.append('lat', meta.lat);
            form.append('lng', meta.lng);
        }
        form.append('from_gallery', meta.from_gallery ? '1' : '0');
        form.append('file', stored.blob, meta.uuid + '.jpg');
        try {
            await api('POST', '/attachments', { token, form });
            state.photoQueue.splice(state.photoQueue.indexOf(meta), 1);
            await db.del('photos', meta.uuid);
        } catch (error) {
            if (error instanceof ApiError && !error.offline && !error.authFailed && error.status < 500) {
                meta.status = 'rejected';
                meta.error = error.message;
                await db.put('photos', { ...stored, status: 'rejected', error: error.message });
                continue;
            }
            throw error;
        }
    }
}

let syncAgain = false;
export async function sync({ manual = false } = {}) {
    if (!state.session || !state.session.token) {
        return;
    }
    if (state.syncing) {
        syncAgain = true;
        return;
    }
    if (!navigator.onLine) {
        state.online = false;
        if (manual) {
            toast('Sin conexión. Sus registros están guardados y se enviarán cuando vuelva la señal.');
        }
        return;
    }
    state.syncing = true;
    state.syncError = '';
    try {
        await pushQueue();      // primero los datos, en orden
        await pushPhotos();     // después las fotos
        await pull();
        state.online = true;
        state.lastSync = nowIso();
        await db.kvSet('lastSync', state.lastSync);
        await touchSession();
        if (manual) {
            toast(rejectedItems().length ? 'Sincronizado, con registros rechazados.' : 'Todo sincronizado.',
                rejectedItems().length ? 'warning' : 'success');
        }
        if (state.screen === 'home' && consentNeeded()) {
            state.screen = 'consent';
        }
    } catch (error) {
        if (error instanceof ApiError && error.authFailed) {
            await sessionRejected(error);
        } else if (error instanceof ApiError && error.offline) {
            state.online = false;
            if (manual) {
                toast('No hay conexión con el servidor. Se intentará de nuevo.');
            }
        } else {
            state.syncError = error.message || String(error);
            if (manual) {
                toast(state.syncError, 'danger');
            }
        }
    } finally {
        state.syncing = false;
        if (syncAgain) {
            syncAgain = false;
            sync();
        }
    }
}

async function enqueue(type, data, time = nowIso()) {
    const item = { uuid: uuid(), type, time, data: plain(data), status: 'pending' };
    item.seq = await db.add('queue', item);
    state.queue.push(item);
    return item;
}

export async function discardRejected(item) {
    if (item.type === 'photo') {
        const index = state.photoQueue.findIndex((photo) => photo.uuid === item.uuid);
        if (index >= 0) {
            state.photoQueue.splice(index, 1);
        }
        await db.del('photos', item.uuid);
    } else {
        const index = state.queue.findIndex((queued) => queued.seq === item.seq);
        if (index >= 0) {
            state.queue.splice(index, 1);
        }
        await db.del('queue', item.seq);
    }
}

export async function retryRejected() {
    for (const item of state.queue.filter((queued) => queued.status === 'rejected')) {
        item.status = 'pending';
        item.error = '';
        await db.put('queue', plain(item));
    }
    for (const meta of state.photoQueue.filter((photo) => photo.status === 'rejected')) {
        const stored = await db.get('photos', meta.uuid);
        meta.status = 'pending';
        meta.error = '';
        if (stored) {
            await db.put('photos', { ...stored, status: 'pending', error: '' });
        }
    }
    await sync({ manual: true });
}

// ---------------------------------------------------------------------------
// Acciones de la persona
// ---------------------------------------------------------------------------
export async function acceptConsent() {
    const version = state.config.policy_version;
    await enqueue('consent', { policy_version: version });
    state.localConsent = version;
    await db.kvSet('localConsent', version);
    state.screen = 'home';
    sync();
}

export async function startWorkday(reading) {
    const item = await enqueue('workday_start', {
        date: todayStr(), lat: reading.lat, lng: reading.lng, accuracy: reading.accuracy,
    });
    state.workday = { uuid: item.uuid, date: todayStr(), start_time: item.time };
    await db.kvSet('workday', plain(state.workday));
    sync();
}

export async function endWorkday(reading) {
    await enqueue('workday_end', {
        workday_uuid: state.workday.uuid, lat: reading.lat, lng: reading.lng, accuracy: reading.accuracy,
    });
    state.workday = null;
    await db.kvSet('workday', null);
    sync();
}

async function saveDraft(visitId) {
    await db.put('drafts', plain(state.drafts[visitId]));
}

export async function persistDraft(visitId) {
    if (state.drafts[visitId]) {
        await saveDraft(visitId);
    }
}

/* Guarda una foto en el teléfono y la deja en la cola de subida. */
export async function addPhoto(visitId, stage, shot, reading) {
    const meta = {
        uuid: uuid(),
        visit_id: visitId,
        stage,
        taken_at: nowIso(),
        lat: reading ? reading.lat : null,
        lng: reading ? reading.lng : null,
        from_gallery: Boolean(shot.fromGallery),
        status: 'pending',
    };
    await db.put('photos', { ...meta, blob: shot.blob });
    state.photoQueue.push(meta);
    return { uuid: meta.uuid, thumb: shot.thumb };
}

export async function removePhoto(photoUuid) {
    const index = state.photoQueue.findIndex((photo) => photo.uuid === photoUuid);
    if (index >= 0) {
        state.photoQueue.splice(index, 1);
    }
    await db.del('photos', photoUuid);
}

export async function checkin(visit, reading, distance, shot) {
    const pdv = getPdv(visit);
    const item = await enqueue('checkin', {
        visit_id: visit.id,
        lat: reading.lat,
        lng: reading.lng,
        accuracy: reading.accuracy,
        low_accuracy: Boolean(reading.lowAccuracy),
        distance_m: distance === null ? 0 : Math.round(distance * 10) / 10,
    });
    const photo = await addPhoto(visit.id, 'checkin', shot, reading);
    state.drafts[visit.id] = {
        visit_id: visit.id,
        visit: plain(visit),
        pdv: plain(pdv),
        state: 'in_progress',
        checkin: {
            time: item.time,
            distance_m: distance,
            out_of_geofence: distance !== null && distance > (pdv.radius_m || 100),
            low_accuracy: Boolean(reading.lowAccuracy),
            photo,
        },
        before: { answers: {}, photos: [], done: false },
        after: { answers: {}, photos: [], done: false },
        stockouts: [],
        stockoutsDone: false,
    };
    await saveDraft(visit.id);
    sync();
}

export async function checkout(visit, reading) {
    const draft = state.drafts[visit.id];
    const toAnswers = (answers) => Object.entries(answers)
        .filter(([, value]) => value !== '' && value !== null && value !== undefined)
        .map(([questionId, value]) => ({ question_id: Number(questionId), value }));
    for (const stage of ['before', 'after']) {
        const answers = toAnswers(draft[stage].answers);
        if (answers.length) {
            await enqueue('answers', { visit_id: visit.id, stage, answers });
        }
    }
    if (draft.stockouts.length) {
        await enqueue('stockouts', { visit_id: visit.id, lines: draft.stockouts });
    }
    const item = await enqueue('checkout', {
        visit_id: visit.id, lat: reading.lat, lng: reading.lng, accuracy: reading.accuracy,
    });
    draft.state = 'done';
    draft.checkout = { time: item.time };
    await saveDraft(visit.id);
    sync();
}

export async function markNotDone(visit, reasonId, note, reading, shot) {
    const item = await enqueue('not_done', {
        visit_id: visit.id,
        reason_id: reasonId,
        note: note || '',
        lat: reading ? reading.lat : null,
        lng: reading ? reading.lng : null,
        accuracy: reading ? reading.accuracy : null,
    });
    if (shot) {
        await addPhoto(visit.id, 'not_done', shot, reading);
    }
    const reason = state.reasons.find((candidate) => candidate.id === reasonId);
    state.drafts[visit.id] = {
        visit_id: visit.id,
        visit: plain(visit),
        pdv: plain(getPdv(visit)),
        state: 'not_done',
        notDone: { time: item.time, reason: reason ? reason.name : '' },
    };
    await saveDraft(visit.id);
    sync();
}

/* Descarga la app Android. El archivo no es público: Odoo entrega, a quien tiene sesión,
 * un enlace que vence en minutos. Al abrirlo el navegador del teléfono baja el APK. */
export async function downloadAndroidApp() {
    try {
        const data = await api('POST', '/app/ticket', { token: state.session && state.session.token, json: {} });
        if (!data || !data.android) {
            toast('No hay una versión de la app publicada.', 'warning');
            return;
        }
        window.location.href = getServer() + data.android.download;
    } catch (error) {
        if (error instanceof ApiError && error.authFailed) {
            await sessionRejected(error);
        } else {
            toast(error instanceof ApiError && error.offline
                ? 'Necesita conexión para descargar la app.'
                : error.message, 'warning');
        }
    }
}

export function goHome() {
    state.currentVisitId = null;
    state.screen = 'home';
}

export function goVisit(visitId) {
    state.currentVisitId = visitId;
    state.screen = 'visit';
}

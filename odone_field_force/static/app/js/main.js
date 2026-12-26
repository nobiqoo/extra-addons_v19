/* App de fuerza de campo: pantallas. */
import { ApiError } from './api.js';
import { CameraModal, GpsCapture, TopBar } from './components.js';
import { appVersion, getServer, isNative, setServer } from './config.js';
import { distanceM, formatDistance } from './geo.js';
import {
    acceptConsent, addPhoto, allVisits, checkin, checkout, discardRejected, downloadAndroidApp, endWorkday,
    formatDateTime,
    formatDay, formatTime, getPdv, getVisit, goHome, goVisit, handleBack, init, login, logout, markNotDone, openVisit,
    pendingCount, persistDraft, rejectedItems, removePhoto, retryRejected, startWorkday, state, sync, toast,
    todayStr, visitState,
} from './store.js';

const { Component, xml, useState, mount } = owl;

const ANDROID_ICON = `<svg viewBox="0 0 24 24" width="26" height="26" aria-hidden="true"><path fill="currentColor" d="M6 18c0 .55.45 1 1 1h1v3.5a1.5 1.5 0 0 0 3 0V19h2v3.5a1.5 1.5 0 0 0 3 0V19h1c.55 0 1-.45 1-1V8H6v10zM3.5 8A1.5 1.5 0 0 0 2 9.5v7a1.5 1.5 0 0 0 3 0v-7A1.5 1.5 0 0 0 3.5 8zm17 0A1.5 1.5 0 0 0 19 9.5v7a1.5 1.5 0 0 0 3 0v-7A1.5 1.5 0 0 0 20.5 8zm-4.97-5.84 1.3-1.3a.5.5 0 0 0-.7-.7l-1.48 1.48A5.84 5.84 0 0 0 12 1c-.96 0-1.86.23-2.66.63L7.85.15a.5.5 0 0 0-.7.7l1.31 1.31A5.98 5.98 0 0 0 6 7h12a5.98 5.98 0 0 0-2.47-4.84zM10 5H9V4h1v1zm5 0h-1V4h1v1z"/></svg>`;
const androidIcon = owl.markup(ANDROID_ICON);

const STATE_LABELS = {
    planned: 'Planeada',
    in_progress: 'En curso',
    done: 'Realizada',
    not_done: 'No realizada',
    cancelled: 'Cancelada',
};
const KIND_LABELS = { total: 'Agotado total', low: 'Bajo inventario', excess: 'Sobreinventario' };
const TYPE_LABELS = {
    consent: 'Autorización de datos',
    workday_start: 'Inicio de jornada',
    workday_end: 'Fin de jornada',
    checkin: 'Check-in',
    answers: 'Checklist',
    stockouts: 'Agotados',
    checkout: 'Check-out',
    not_done: 'Visita no realizada',
    photo: 'Foto',
};

function distanceToPdv(pdv, position) {
    if (!pdv || !pdv.has_location || !position) {
        return null;
    }
    return distanceM(position.lat, position.lng, pdv.lat, pdv.lng);
}

function mapsUrl(pdv) {
    return `https://www.google.com/maps/dir/?api=1&destination=${pdv.lat},${pdv.lng}`;
}

// ---------------------------------------------------------------------------
// Inicio de sesión
// ---------------------------------------------------------------------------
class LoginScreen extends Component {
    static template = xml`
        <div class="screen login">
            <form class="login-card" t-on-submit.prevent="submit">
                <img src="/odone_field_force/static/app/icons/icon-192.png" alt="" width="84" height="84"/>
                <h1>Fuerza de campo</h1>
                <p t-if="store.loginMessage" class="alert warning" t-esc="store.loginMessage"/>
                <label t-if="form.askServer">Servidor de Odoo
                    <input type="text" inputmode="url" autocapitalize="off" autocomplete="off" spellcheck="false" name="server"
                           t-model.trim="form.server" placeholder="https://empresa.odoo.com"/>
                </label>
                <label>Documento
                    <input type="text" inputmode="numeric" autocomplete="username" name="document"
                           t-model.trim="form.document" placeholder="Número de documento"/>
                </label>
                <label>PIN
                    <input type="password" inputmode="numeric" autocomplete="current-password" name="pin"
                           maxlength="8" t-model="form.pin" placeholder="PIN"/>
                </label>
                <p t-if="form.error" class="alert danger" t-esc="form.error"/>
                <button class="btn primary block" type="submit" t-att-disabled="form.busy">
                    <t t-if="form.busy">Ingresando…</t><t t-else="">Ingresar</t>
                </button>
                <p class="muted small center">Necesita conexión solo para iniciar sesión.
                    Después puede trabajar sin señal.</p>
                <button t-if="native and !form.askServer" type="button" class="link center"
                        t-on-click="() => this.form.askServer = true">Servidor: <t t-esc="form.server"/> · Cambiar</button>
            </form>
        </div>`;
    static props = [];

    setup() {
        this.store = useState(state);
        this.native = isNative;
        const server = getServer();
        this.form = useState({
            document: '', pin: '', error: '', busy: false, server, askServer: isNative && !server,
        });
    }
    async submit() {
        if (!this.form.document || !this.form.pin) {
            this.form.error = 'Escriba su documento y su PIN.';
            return;
        }
        this.form.busy = true;
        this.form.error = '';
        try {
            if (isNative) {
                this.form.server = setServer(this.form.server);
            }
            await login(this.form.document, this.form.pin);
        } catch (error) {
            if (error instanceof ApiError && error.offline) {
                this.form.error = isNative
                    ? 'No se pudo conectar con el servidor. Revise la conexión y la dirección del servidor.'
                    : 'No hay conexión. Para iniciar sesión necesita señal o wifi.';
                this.form.askServer = isNative;
            } else {
                this.form.error = error.message;
            }
        } finally {
            this.form.busy = false;
        }
    }
}

// ---------------------------------------------------------------------------
// Autorización de tratamiento de datos
// ---------------------------------------------------------------------------
class ConsentScreen extends Component {
    static template = xml`
        <div class="screen">
            <TopBar title="'Autorización de datos'"/>
            <main class="content">
                <section class="card">
                    <h2>Tratamiento de su ubicación</h2>
                    <p class="policy" t-esc="store.config.policy_text"/>
                    <p class="muted small">Versión de la política: <t t-esc="store.config.policy_version"/></p>
                </section>
                <label class="check">
                    <input type="checkbox" t-model="ui.accepted"/>
                    <span>He leído y autorizo el tratamiento de mis datos de ubicación durante mi jornada laboral.</span>
                </label>
                <button class="btn primary block" t-att-disabled="!ui.accepted or ui.busy" t-on-click="accept">
                    Aceptar y continuar
                </button>
            </main>
        </div>`;
    static components = { TopBar };
    static props = [];

    setup() {
        this.store = useState(state);
        this.ui = useState({ accepted: false, busy: false });
    }
    async accept() {
        this.ui.busy = true;
        await acceptConsent();
    }
}

// ---------------------------------------------------------------------------
// Inicio: jornada y ruta
// ---------------------------------------------------------------------------
class HomeScreen extends Component {
    static template = xml`
        <div class="screen">
            <TopBar title="firstName" subtitle="store.profile and store.profile.role_label"/>
            <main class="content">
                <section class="card workday" t-att-class="{ active: store.workday }">
                    <t t-if="!ui.gps">
                        <div>
                            <strong t-if="store.workday">Jornada iniciada a las <t t-esc="formatTime(store.workday.start_time)"/></strong>
                            <strong t-else="">Jornada sin iniciar</strong>
                            <small t-if="!store.workday">Inicie la jornada para registrar sus visitas.</small>
                        </div>
                        <button t-if="store.workday" class="btn ghost" t-on-click="() => this.askGps('end')">Finalizar</button>
                        <button t-else="" class="btn primary" t-on-click="() => this.askGps('start')">Iniciar jornada</button>
                    </t>
                    <t t-else="">
                        <div class="stack">
                            <strong t-if="ui.gps === 'start'">Iniciar jornada</strong>
                            <strong t-else="">Finalizar jornada</strong>
                            <GpsCapture onChange.bind="onGps"/>
                            <div class="row">
                                <button class="btn ghost" t-on-click="() => this.ui.gps = false">Cancelar</button>
                                <button class="btn primary grow" t-att-disabled="!ui.ready or ui.busy" t-on-click="confirmWorkday">
                                    Confirmar
                                </button>
                            </div>
                        </div>
                    </t>
                </section>

                <button t-if="store.update" class="alert info update" t-att-disabled="ui.downloading" t-on-click="download">
                    <strong>Hay una versión nueva de la app (<t t-esc="store.update.version"/>).</strong>
                    Toque aquí para descargarla e instalarla encima de esta.
                </button>

                <div class="tabs">
                    <button t-att-class="{ active: ui.tab === 'today' }" t-on-click="() => this.ui.tab = 'today'">Hoy</button>
                    <button t-att-class="{ active: ui.tab === 'week' }" t-on-click="() => this.ui.tab = 'week'">Mi semana</button>
                </div>

                <t t-if="ui.tab === 'today'">
                    <p t-if="!todayVisits.length" class="empty">No tiene visitas programadas para hoy.</p>
                    <t t-foreach="todayVisits" t-as="visit" t-key="visit.id">
                        <t t-call="ff.visitCard"/>
                    </t>
                </t>
                <t t-else="">
                    <p t-if="!weekGroups.length" class="empty">No hay visitas programadas en los próximos días.</p>
                    <t t-foreach="weekGroups" t-as="group" t-key="group.date">
                        <h3 class="day-title" t-esc="group.label"/>
                        <t t-foreach="group.visits" t-as="visit" t-key="visit.id">
                            <t t-call="ff.visitCard"/>
                        </t>
                    </t>
                </t>
                <button t-if="store.androidOffer" class="btn android block" t-att-disabled="ui.downloading" t-on-click="download">
                    <t t-out="androidIcon"/>
                    <span>App para Android<small>Versión <t t-esc="store.androidOffer.version"/> · Descargar e instalar</small></span>
                </button>
                <p class="muted small center" t-if="store.lastSync">
                    Última sincronización: <t t-esc="formatDateTime(store.lastSync)"/>
                </p>
            </main>
        </div>`;
    static components = { TopBar, GpsCapture };
    static props = [];

    setup() {
        this.store = useState(state);
        this.ui = useState({ tab: 'today', gps: false, ready: false, busy: false, downloading: false });
        this.androidIcon = androidIcon;
        this.reading = null;
        this.formatTime = formatTime;
        this.formatDateTime = formatDateTime;
    }
    async download() {
        this.ui.downloading = true;
        try {
            await downloadAndroidApp();
        } finally {
            this.ui.downloading = false;
        }
    }
    get firstName() {
        const name = (this.store.profile && this.store.profile.name) || 'Fuerza de campo';
        return 'Hola, ' + name.split(' ')[0];
    }
    get todayVisits() {
        const today = todayStr();
        return allVisits(this.store)
            .filter((visit) => visit.planned_date === today || visitState(visit, this.store) === 'in_progress')
            .sort((a, b) => a.sequence - b.sequence || a.id - b.id);
    }
    get weekGroups() {
        const today = todayStr();
        const groups = {};
        for (const visit of allVisits(this.store)) {
            if (visit.planned_date >= today) {
                (groups[visit.planned_date] = groups[visit.planned_date] || []).push(visit);
            }
        }
        return Object.keys(groups).sort().map((date) => ({
            date,
            label: date === today ? 'Hoy' : formatDay(date),
            visits: groups[date].sort((a, b) => a.sequence - b.sequence || a.id - b.id),
        }));
    }
    pdv(visit) {
        return getPdv(visit, this.store);
    }
    stateOf(visit) {
        return visitState(visit, this.store);
    }
    stateLabel(visit) {
        return STATE_LABELS[visitState(visit, this.store)] || '';
    }
    distance(visit) {
        return formatDistance(distanceToPdv(getPdv(visit, this.store), this.store.position));
    }
    open(visit) {
        goVisit(visit.id);
    }
    askGps(mode) {
        if (mode === 'end' && openVisit(this.store)) {
            toast('Tiene una visita en curso. Haga el check-out antes de finalizar la jornada.', 'warning');
            return;
        }
        this.reading = null;
        this.ui.ready = false;
        this.ui.gps = mode;
    }
    onGps({ reading, ready }) {
        this.reading = reading;
        this.ui.ready = ready;
    }
    async confirmWorkday() {
        this.ui.busy = true;
        try {
            if (this.ui.gps === 'start') {
                await startWorkday(this.reading);
                toast('Jornada iniciada.', 'success');
            } else {
                await endWorkday(this.reading);
                toast('Jornada finalizada.', 'success');
            }
            this.ui.gps = false;
        } finally {
            this.ui.busy = false;
        }
    }
}

// Tarjeta de visita compartida por las dos pestañas del inicio.
owl.App.registerTemplate('ff.visitCard', `
    <button class="card visit-card" t-att-class="'state-' + stateOf(visit)" t-on-click="() => this.open(visit)">
        <div class="visit-main">
            <strong t-esc="pdv(visit).name"/>
            <span class="muted" t-esc="pdv(visit).customer"/>
            <span class="muted small" t-esc="pdv(visit).address"/>
        </div>
        <div class="visit-side">
            <span class="chip" t-att-class="'chip-' + stateOf(visit)" t-esc="stateLabel(visit)"/>
            <span class="muted small" t-if="distance(visit)" t-esc="distance(visit)"/>
        </div>
    </button>`);

// ---------------------------------------------------------------------------
// Fotos de una etapa
// ---------------------------------------------------------------------------
class PhotoStrip extends Component {
    static template = xml`
        <div class="photos">
            <div t-foreach="props.photos" t-as="photo" t-key="photo.uuid" class="photo">
                <img t-att-src="photo.thumb" alt="Foto"/>
                <button t-if="!props.readonly" class="photo-remove" t-on-click="() => props.onRemove(photo)" aria-label="Quitar foto">×</button>
            </div>
            <button t-if="!props.readonly" class="photo-add" t-on-click="props.onAdd">
                <span>＋</span>Foto
            </button>
        </div>`;
    static props = ['photos', 'onAdd?', 'onRemove?', 'readonly?'];
}

// ---------------------------------------------------------------------------
// Visita
// ---------------------------------------------------------------------------
class VisitScreen extends Component {
    static template = xml`
        <div class="screen">
            <TopBar title="pdv.name" subtitle="pdv.customer" onBack.bind="back"/>
            <main class="content">

                <!-- Resumen del punto -->
                <t t-if="ui.view === 'main'">
                    <section class="card">
                        <div class="row between">
                            <span class="chip" t-att-class="'chip-' + status" t-esc="statusLabel"/>
                            <span class="muted small" t-esc="dayLabel"/>
                        </div>
                        <p class="address" t-esc="pdv.address or 'Sin dirección registrada'"/>
                        <div class="row between">
                            <span class="muted small" t-if="distanceText">A <t t-esc="distanceText"/> de usted</span>
                            <a t-if="pdv.has_location" class="link" t-att-href="mapsUrl" target="_blank" rel="noopener">Cómo llegar</a>
                        </div>
                    </section>

                    <t t-if="status === 'planned'">
                        <p t-if="!isToday" class="alert info">Esta visita está programada para otro día.</p>
                        <p t-elif="!store.workday" class="alert info">Inicie su jornada en la pantalla de inicio para registrar la visita.</p>
                        <p t-elif="otherOpen" class="alert warning">Tiene otra visita en curso. Haga su check-out antes de iniciar esta.</p>
                        <button class="btn primary block" t-att-disabled="!canStart" t-on-click="() => this.go('checkin')">Hacer check-in</button>
                        <button class="btn ghost block" t-att-disabled="!isToday" t-on-click="() => this.go('notdone')">No se pudo realizar</button>
                    </t>

                    <t t-elif="status === 'in_progress'">
                        <p t-if="draft.checkin.out_of_geofence" class="alert warning">
                            El check-in quedó a <t t-esc="formatDistance(draft.checkin.distance_m)"/> del punto, fuera de la
                            geocerca. La visita continúa y su supervisor la revisará.
                        </p>
                        <p class="muted small">Check-in a las <t t-esc="formatTime(draft.checkin.time)"/></p>
                        <button class="card step" t-att-class="{ done: stepDone('before') }" t-on-click="() => this.go('before')">
                            <span class="step-mark"/><div><strong>Cómo encontré el punto</strong>
                            <small t-esc="stepHint('before')"/></div>
                        </button>
                        <button class="card step" t-att-class="{ done: draft.stockouts.length }" t-on-click="() => this.go('stockouts')">
                            <span class="step-mark"/><div><strong>Agotados y pedido</strong>
                            <small t-if="draft.stockouts.length"><t t-esc="draft.stockouts.length"/> producto(s) reportado(s)</small>
                            <small t-else="">Opcional: reporte productos agotados o con bajo inventario</small></div>
                        </button>
                        <button class="card step" t-att-class="{ done: stepDone('after') }" t-on-click="() => this.go('after')">
                            <span class="step-mark"/><div><strong>Cómo entregué el punto</strong>
                            <small t-esc="stepHint('after')"/></div>
                        </button>
                        <ul t-if="missing.length" class="alert info list">
                            <li t-foreach="missing" t-as="item" t-key="item" t-esc="item"/>
                        </ul>
                        <button class="btn primary block" t-att-disabled="missing.length" t-on-click="() => this.go('checkout')">Hacer check-out</button>
                    </t>

                    <t t-elif="status === 'done'">
                        <section class="card">
                            <h3>Visita realizada</h3>
                            <p t-if="draft and draft.checkin" class="muted">
                                Check-in <t t-esc="formatTime(draft.checkin.time)"/>
                                <t t-if="draft.checkout"> · Check-out <t t-esc="formatTime(draft.checkout.time)"/></t>
                            </p>
                            <p t-elif="visit.checkin_time" class="muted">
                                Check-in <t t-esc="formatTime(visit.checkin_time)"/> · Check-out <t t-esc="formatTime(visit.checkout_time)"/>
                                (<t t-esc="visit.duration_min"/> min)
                            </p>
                            <p t-if="draft" class="muted small">Pendiente de sincronizar con Odoo.</p>
                        </section>
                    </t>

                    <t t-elif="status === 'not_done'">
                        <section class="card">
                            <h3>Visita no realizada</h3>
                            <p t-if="draft and draft.notDone" class="muted" t-esc="draft.notDone.reason"/>
                            <p t-if="draft" class="muted small">Pendiente de sincronizar con Odoo.</p>
                        </section>
                    </t>
                </t>

                <!-- Check-in -->
                <t t-elif="ui.view === 'checkin'">
                    <h2>Check-in</h2>
                    <GpsCapture strict="true" onChange.bind="onGps" distanceTo.bind="distanceFrom"/>
                    <p t-if="ui.ready and outOfGeofence" class="alert warning">
                        Está a <t t-esc="formatDistance(ui.distance)"/> del punto planeado (radio de <t t-esc="pdv.radius_m"/> m).
                        Puede continuar: la visita quedará marcada para revisión.
                    </p>
                    <section class="card">
                        <strong>Foto de llegada (obligatoria)</strong>
                        <PhotoStrip photos="shotList" onAdd.bind="openCamera" onRemove.bind="clearShot" readonly="!!ui.shot"/>
                        <button t-if="ui.shot" class="link" t-on-click="openCamera">Tomar otra foto</button>
                    </section>
                    <div class="row">
                        <button class="btn ghost" t-on-click="() => this.go('main')">Cancelar</button>
                        <button class="btn primary grow" t-att-disabled="!ui.ready or !ui.shot or ui.busy" t-on-click="confirmCheckin">
                            Confirmar check-in
                        </button>
                    </div>
                </t>

                <!-- Checklist antes / después -->
                <t t-elif="ui.view === 'before' or ui.view === 'after'">
                    <h2 t-esc="template ? template.name : 'Reporte'"/>
                    <p t-if="!template" class="empty">Este punto no tiene checklist configurado.</p>
                    <t t-if="template">
                        <section class="card" t-foreach="template.questions" t-as="question" t-key="question.id">
                            <div class="question">
                                <span><t t-esc="question.name"/><em t-if="question.required"> *</em></span>
                                <div t-if="question.type === 'yesno'" class="segmented">
                                    <button t-att-class="{ active: stage.answers[question.id] === true }"
                                            t-on-click="() => this.answer(question, true)">Sí</button>
                                    <button t-att-class="{ active: stage.answers[question.id] === false }"
                                            t-on-click="() => this.answer(question, false)">No</button>
                                </div>
                                <input t-elif="question.type === 'number'" type="number" inputmode="decimal"
                                       t-att-aria-label="question.name"
                                       t-att-value="stage.answers[question.id]"
                                       t-on-change="(ev) => this.answerNumber(question, ev)"/>
                                <select t-elif="question.type === 'selection'" t-att-aria-label="question.name"
                                        t-on-change="(ev) => this.answer(question, ev.target.value)">
                                    <option value="">Seleccione…</option>
                                    <option t-foreach="question.options" t-as="option" t-key="option" t-att-value="option"
                                            t-att-selected="stage.answers[question.id] === option" t-esc="option"/>
                                </select>
                                <textarea t-else="" rows="2" t-att-value="stage.answers[question.id] or ''"
                                          t-att-aria-label="question.name"
                                          t-on-change="(ev) => this.answer(question, ev.target.value)"/>
                            </div>
                        </section>
                        <section class="card">
                            <strong>Fotos<t t-if="template.min_photos"> (mínimo <t t-esc="template.min_photos"/>)</t></strong>
                            <PhotoStrip photos="stage.photos" onAdd.bind="openCamera" onRemove.bind="removeStagePhoto"/>
                        </section>
                        <p t-if="ui.error" class="alert danger" t-esc="ui.error"/>
                    </t>
                    <div class="row">
                        <button class="btn ghost" t-on-click="() => this.go('main')">Volver</button>
                        <button t-if="template" class="btn primary grow" t-on-click="saveStage">Guardar</button>
                    </div>
                </t>

                <!-- Agotados -->
                <t t-elif="ui.view === 'stockouts'">
                    <h2>Agotados y pedido</h2>
                    <section class="card" t-if="draft.stockouts.length">
                        <div class="line" t-foreach="draft.stockouts" t-as="line" t-key="line_index">
                            <div>
                                <strong t-esc="productName(line.product_id)"/>
                                <small><t t-esc="kindLabel(line.kind)"/><t t-if="line.kind !== 'excess'"> · Pedir <t t-esc="line.qty"/></t>
                                    <t t-else=""> · Aprox. <t t-esc="line.qty"/></t></small>
                            </div>
                            <button class="icon-btn danger" t-on-click="() => this.removeLine(line_index)" aria-label="Quitar">×</button>
                        </div>
                    </section>

                    <section class="card" t-if="ui.product">
                        <strong t-esc="ui.product.name"/>
                        <small class="muted" t-if="ui.product.code">Ref. <t t-esc="ui.product.code"/></small>
                        <div class="segmented three">
                            <button t-foreach="kinds" t-as="kind" t-key="kind[0]" t-att-class="{ active: ui.kind === kind[0] }"
                                    t-on-click="() => this.ui.kind = kind[0]" t-esc="kind[1]"/>
                        </div>
                        <label><t t-if="ui.kind === 'excess'">Cantidad aproximada</t><t t-else="">Cantidad a pedir</t>
                            <input type="number" inputmode="numeric" min="1" step="1" t-model="ui.qty" name="qty"/>
                        </label>
                        <p t-if="ui.error" class="alert danger" t-esc="ui.error"/>
                        <div class="row">
                            <button class="btn ghost" t-on-click="() => this.ui.product = null">Cancelar</button>
                            <button class="btn primary grow" t-on-click="addLine">Agregar</button>
                        </div>
                    </section>
                    <t t-else="">
                        <input class="search" type="search" placeholder="Buscar por nombre, referencia o código de barras"
                               t-model="ui.search" name="search"/>
                        <p t-if="!matches.length" class="empty">No hay productos que coincidan.</p>
                        <button class="card product" t-foreach="matches" t-as="product" t-key="product.id"
                                t-on-click="() => this.pickProduct(product)">
                            <strong t-esc="product.name"/>
                            <small class="muted"><t t-if="product.code">Ref. <t t-esc="product.code"/></t>
                                <t t-if="product.barcode"> · <t t-esc="product.barcode"/></t></small>
                        </button>
                    </t>
                    <button t-if="!ui.product" class="btn primary block" t-on-click="saveStockouts">Listo</button>
                </t>

                <!-- Check-out -->
                <t t-elif="ui.view === 'checkout'">
                    <h2>Check-out</h2>
                    <GpsCapture onChange.bind="onGps" distanceTo.bind="distanceFrom"/>
                    <section class="card">
                        <p>Se enviará el reporte del punto<t t-if="draft.stockouts.length"> y
                            <t t-esc="draft.stockouts.length"/> agotado(s) para gestionar el pedido</t>.</p>
                    </section>
                    <div class="row">
                        <button class="btn ghost" t-on-click="() => this.go('main')">Cancelar</button>
                        <button class="btn primary grow" t-att-disabled="!ui.ready or ui.busy" t-on-click="confirmCheckout">
                            Confirmar check-out
                        </button>
                    </div>
                </t>

                <!-- No realizada -->
                <t t-elif="ui.view === 'notdone'">
                    <h2>Visita no realizada</h2>
                    <section class="card">
                        <label>Motivo *
                            <select t-model.number="ui.reasonId" name="reason">
                                <option value="0">Seleccione…</option>
                                <option t-foreach="reasons" t-as="reason" t-key="reason.id" t-att-value="reason.id" t-esc="reason.name"/>
                            </select>
                        </label>
                        <label>Observación
                            <textarea rows="2" t-model="ui.note" name="note"/>
                        </label>
                        <strong>Foto (opcional)</strong>
                        <PhotoStrip photos="shotList" onAdd.bind="openCamera" onRemove.bind="clearShot"/>
                    </section>
                    <GpsCapture onChange.bind="onGps"/>
                    <p t-if="ui.error" class="alert danger" t-esc="ui.error"/>
                    <div class="row">
                        <button class="btn ghost" t-on-click="() => this.go('main')">Cancelar</button>
                        <button class="btn primary grow" t-att-disabled="ui.busy or (!ui.ready and !ui.gpsError)" t-on-click="confirmNotDone">
                            Guardar
                        </button>
                    </div>
                </t>
            </main>
            <CameraModal t-if="ui.camera" onShot.bind="onShot" onClose.bind="closeCamera"
                         watermark.bind="watermark" title="pdv.name"/>
        </div>`;
    static components = { TopBar, GpsCapture, CameraModal, PhotoStrip };
    static props = [];

    setup() {
        this.store = useState(state);
        this.ui = useState({
            view: 'main', ready: false, gpsError: '', distance: null, shot: null, camera: false, busy: false,
            error: '', search: '', product: null, kind: 'total', qty: '', reasonId: 0, note: '',
        });
        this.reading = null;
        this.formatTime = formatTime;
        this.formatDistance = formatDistance;
        this.kinds = Object.entries(KIND_LABELS);
    }

    // -- datos ---------------------------------------------------------------
    get visit() {
        return getVisit(this.store.currentVisitId, this.store) || { id: 0, partner_id: 0, planned_date: '' };
    }
    get pdv() {
        return getPdv(this.visit, this.store);
    }
    get draft() {
        return this.store.drafts[this.visit.id];
    }
    get status() {
        return visitState(this.visit, this.store);
    }
    get statusLabel() {
        return STATE_LABELS[this.status] || '';
    }
    get isToday() {
        return this.visit.planned_date === todayStr();
    }
    get dayLabel() {
        return this.isToday ? 'Hoy' : (this.visit.planned_date ? formatDay(this.visit.planned_date) : '');
    }
    get otherOpen() {
        const open = openVisit(this.store);
        return Boolean(open) && open.id !== this.visit.id;
    }
    get canStart() {
        return this.isToday && Boolean(this.store.workday) && !this.otherOpen;
    }
    get distanceText() {
        return formatDistance(distanceToPdv(this.pdv, this.store.position));
    }
    get mapsUrl() {
        return mapsUrl(this.pdv);
    }
    get outOfGeofence() {
        return this.ui.distance !== null && this.ui.distance > (this.pdv.radius_m || 100);
    }
    get shotList() {
        return this.ui.shot ? [{ uuid: 'shot', thumb: this.ui.shot.thumb }] : [];
    }
    get template() {
        const id = this.ui.view === 'after' ? this.pdv.checklist_after_id : this.pdv.checklist_before_id;
        return id ? this.store.checklists[id] : null;
    }
    get stage() {
        return this.draft[this.ui.view];
    }
    get reasons() {
        return this.store.reasons.filter((reason) => reason.kind === 'not_done');
    }
    get matches() {
        const portfolio = this.pdv.portfolio;
        const words = this.ui.search.toLowerCase().split(/\s+/).filter(Boolean);
        const used = new Set(this.draft.stockouts.map((line) => line.product_id));
        const result = [];
        for (const product of this.store.products) {
            if (used.has(product.id) || (portfolio && !portfolio.includes(product.id))) {
                continue;
            }
            const text = `${product.name} ${product.code} ${product.barcode}`.toLowerCase();
            if (words.every((word) => text.includes(word))) {
                result.push(product);
                if (result.length >= 40) {
                    break;
                }
            }
        }
        return result;
    }
    templateFor(stageName) {
        const id = stageName === 'after' ? this.pdv.checklist_after_id : this.pdv.checklist_before_id;
        return id ? this.store.checklists[id] : null;
    }
    stepDone(stageName) {
        return !this.templateFor(stageName) || this.draft[stageName].done;
    }
    stepHint(stageName) {
        if (!this.templateFor(stageName)) {
            return 'No aplica en este punto';
        }
        return this.draft[stageName].done ? 'Completo' : 'Pendiente: checklist y fotos';
    }
    get missing() {
        const missing = [];
        if (!this.stepDone('before')) {
            missing.push('Falta el reporte de cómo encontró el punto.');
        }
        if (!this.stepDone('after')) {
            missing.push('Falta el reporte de cómo entregó el punto.');
        }
        return missing;
    }
    productName(productId) {
        const product = this.store.products.find((candidate) => candidate.id === productId);
        return product ? product.name : 'Producto';
    }
    kindLabel(kind) {
        return KIND_LABELS[kind];
    }

    // -- navegación ----------------------------------------------------------
    go(view) {
        Object.assign(this.ui, {
            view, ready: false, gpsError: '', distance: null, shot: null, error: '', product: null, search: '',
        });
        this.reading = null;
        window.scrollTo(0, 0);
    }
    back() {
        if (this.ui.view === 'main') {
            goHome();
        } else {
            this.go('main');
        }
    }

    // -- GPS y cámara --------------------------------------------------------
    distanceFrom(reading) {
        return distanceToPdv(this.pdv, reading);
    }
    onGps({ reading, ready, error }) {
        this.reading = reading;
        this.ui.ready = ready;
        this.ui.gpsError = error || '';
        this.ui.distance = reading ? distanceToPdv(this.pdv, reading) : null;
    }
    watermark() {
        const position = this.reading || this.store.position;
        return [
            position ? `${position.lat.toFixed(6)}, ${position.lng.toFixed(6)}` : 'Sin ubicación',
            this.pdv.name,
        ];
    }
    openCamera() {
        this.ui.camera = true;
    }
    closeCamera() {
        this.ui.camera = false;
    }
    clearShot() {
        this.ui.shot = null;
    }
    async onShot(shot) {
        this.ui.camera = false;
        if (this.ui.view === 'before' || this.ui.view === 'after') {
            const photo = await addPhoto(this.visit.id, this.ui.view, shot, this.reading || this.store.position);
            this.stage.photos.push(photo);
            this.stage.done = false;
            await persistDraft(this.visit.id);
            sync();
        } else {
            this.ui.shot = shot;
        }
    }
    async removeStagePhoto(photo) {
        const photos = this.stage.photos;
        photos.splice(photos.findIndex((candidate) => candidate.uuid === photo.uuid), 1);
        this.stage.done = false;
        await removePhoto(photo.uuid);
        await persistDraft(this.visit.id);
    }

    // -- acciones ------------------------------------------------------------
    async confirmCheckin() {
        this.ui.busy = true;
        try {
            await checkin(this.visit, this.reading, this.ui.distance, this.ui.shot);
            toast('Check-in registrado.', 'success');
            this.go('main');
        } finally {
            this.ui.busy = false;
        }
    }
    async answer(question, value) {
        this.stage.answers[question.id] = value;
        this.stage.done = false;
        await persistDraft(this.visit.id);
    }
    answerNumber(question, event) {
        const text = event.target.value;
        return this.answer(question, text === '' ? '' : Number(text));
    }
    async saveStage() {
        const template = this.template;
        const stage = this.stage;
        const unanswered = template.questions.filter((question) => {
            const value = stage.answers[question.id];
            return question.required && (value === undefined || value === null || value === '');
        });
        if (unanswered.length) {
            this.ui.error = 'Falta responder: ' + unanswered.map((question) => question.name).join('; ');
            return;
        }
        if (stage.photos.length < template.min_photos) {
            this.ui.error = `Tome al menos ${template.min_photos} foto(s) para continuar.`;
            return;
        }
        stage.done = true;
        await persistDraft(this.visit.id);
        this.go('main');
    }
    pickProduct(product) {
        Object.assign(this.ui, { product, kind: 'total', qty: '', error: '' });
    }
    async addLine() {
        const qty = Number(this.ui.qty);
        if (!Number.isInteger(qty) || qty <= 0) {
            this.ui.error = 'Escriba una cantidad entera mayor que 0.';
            return;
        }
        this.draft.stockouts.push({ product_id: this.ui.product.id, kind: this.ui.kind, qty, note: '' });
        Object.assign(this.ui, { product: null, search: '', error: '' });
        await persistDraft(this.visit.id);
    }
    async removeLine(index) {
        this.draft.stockouts.splice(index, 1);
        await persistDraft(this.visit.id);
    }
    async saveStockouts() {
        await persistDraft(this.visit.id);
        this.go('main');
    }
    async confirmCheckout() {
        this.ui.busy = true;
        try {
            await checkout(this.visit, this.reading);
            toast('Visita cerrada. Se enviará a Odoo cuando haya señal.', 'success');
            goHome();
        } finally {
            this.ui.busy = false;
        }
    }
    async confirmNotDone() {
        if (!this.ui.reasonId) {
            this.ui.error = 'Seleccione el motivo.';
            return;
        }
        this.ui.busy = true;
        try {
            await markNotDone(this.visit, this.ui.reasonId, this.ui.note, this.reading, this.ui.shot);
            toast('Visita marcada como no realizada.', 'success');
            goHome();
        } finally {
            this.ui.busy = false;
        }
    }
}

// ---------------------------------------------------------------------------
// Sincronización
// ---------------------------------------------------------------------------
class SyncScreen extends Component {
    static template = xml`
        <div class="screen">
            <TopBar title="'Sincronización'" onBack.bind="back"/>
            <main class="content">
                <section class="card">
                    <div class="row between">
                        <strong t-if="store.online">Con conexión</strong>
                        <strong t-else="">Sin conexión</strong>
                        <span class="muted small" t-if="store.lastSync">Última: <t t-esc="formatDateTime(store.lastSync)"/></span>
                    </div>
                    <p t-if="pending">Hay <strong t-esc="pending"/> registro(s) guardados en el teléfono esperando envío.</p>
                    <p t-else="">Todo lo registrado ya está en Odoo.</p>
                    <p t-if="store.syncError" class="alert danger" t-esc="store.syncError"/>
                    <button class="btn primary block" t-att-disabled="store.syncing" t-on-click="syncNow">
                        <t t-if="store.syncing">Sincronizando…</t><t t-else="">Sincronizar ahora</t>
                    </button>
                </section>

                <section class="card" t-if="rejected.length">
                    <h3>Registros rechazados por Odoo</h3>
                    <div class="line" t-foreach="rejected" t-as="item" t-key="item.uuid">
                        <div>
                            <strong t-esc="typeLabel(item)"/>
                            <small t-esc="item.error"/>
                        </div>
                        <button class="icon-btn danger" t-on-click="() => this.discard(item)" aria-label="Descartar">×</button>
                    </div>
                    <button class="btn ghost block" t-on-click="retry">Reintentar el envío</button>
                </section>

                <section class="card">
                    <strong t-esc="store.profile and store.profile.name"/>
                    <p class="muted small"><t t-esc="store.profile and store.profile.role_label"/> ·
                        <t t-esc="store.profile and store.profile.company"/></p>
                    <p class="muted small">Versión de la app: <t t-esc="version"/></p>
                    <button t-if="store.update" class="link" t-on-click="downloadApp">
                        Actualizar a la versión <t t-esc="store.update.version"/></button>
                    <button t-elif="store.androidOffer" class="link" t-on-click="downloadApp">
                        Descargar la app para Android (versión <t t-esc="store.androidOffer.version"/>)</button>
                    <button class="btn ghost block" t-on-click="signOut">Cerrar sesión</button>
                </section>
            </main>
        </div>`;
    static components = { TopBar };
    static props = [];

    setup() {
        this.store = useState(state);
        this.formatDateTime = formatDateTime;
        this.version = appVersion;
    }
    get pending() {
        return pendingCount(this.store);
    }
    get rejected() {
        return rejectedItems(this.store);
    }
    typeLabel(item) {
        return TYPE_LABELS[item.type] || item.type;
    }
    back() {
        this.store.screen = this.store.prevScreen || 'home';
    }
    syncNow() {
        sync({ manual: true });
    }
    downloadApp() {
        downloadAndroidApp();
    }
    retry() {
        retryRejected();
    }
    discard(item) {
        discardRejected(item);
    }
    async signOut() {
        try {
            await logout();
        } catch (error) {
            toast(error.message, 'warning');
        }
    }
}

// ---------------------------------------------------------------------------
// Raíz
// ---------------------------------------------------------------------------
class Root extends Component {
    static template = xml`
        <t>
            <LoginScreen t-if="store.screen === 'login'"/>
            <ConsentScreen t-elif="store.screen === 'consent'"/>
            <HomeScreen t-elif="store.screen === 'home'"/>
            <VisitScreen t-elif="store.screen === 'visit'" t-key="store.currentVisitId"/>
            <SyncScreen t-elif="store.screen === 'sync'"/>
            <div t-if="store.toast" class="toast" t-att-class="store.toast.kind" t-esc="store.toast.message"/>
        </t>`;
    static components = { LoginScreen, ConsentScreen, HomeScreen, VisitScreen, SyncScreen };
    static props = [];

    setup() {
        this.store = useState(state);
    }
}

async function start() {
    if (isNative) {
        // Empaquetada: los archivos ya van dentro de la app; no hace falta service worker.
        // El botón Atrás del teléfono navega dentro de la app y, en el inicio, la minimiza.
        const nativeApp = window.Capacitor.Plugins && window.Capacitor.Plugins.App;
        if (nativeApp) {
            nativeApp.addListener('backButton', () => {
                if (!handleBack()) {
                    nativeApp.minimizeApp();
                }
            });
        }
    } else if ('serviceWorker' in navigator) {
        navigator.serviceWorker.register('/ff/app/sw.js', { scope: '/ff/app' }).catch(() => {});
    }
    try {
        await init();
    } catch (error) {
        state.loginMessage = 'No se pudo abrir la base local del teléfono: ' + (error.message || error);
        state.screen = 'login';
    }
    document.getElementById('boot').remove();
    await mount(Root, document.body);
    window.ffApp = { state, sync };
}

start();

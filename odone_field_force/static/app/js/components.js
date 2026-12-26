/* Componentes compartidos: lectura de GPS, cámara y barra superior. */
import { formatDistance, watchBestPosition } from './geo.js';
import { pendingCount, pushBack, state } from './store.js';

const { Component, xml, useState, onMounted, onWillUnmount, useRef } = owl;

const QUICK_WAIT_S = 15;
const MAX_PHOTO_PX = 1600;
const THUMB_PX = 240;

// ---------------------------------------------------------------------------
// Barra superior
// ---------------------------------------------------------------------------
export class TopBar extends Component {
    static template = xml`
        <header class="topbar">
            <button t-if="props.onBack" class="icon-btn" t-on-click="props.onBack" aria-label="Volver">‹</button>
            <div class="topbar-title">
                <strong t-esc="props.title"/>
                <small t-if="props.subtitle" t-esc="props.subtitle"/>
            </div>
            <button class="sync-pill" t-att-class="{ offline: !store.online, busy: store.syncing }"
                    t-on-click="openSync" aria-label="Sincronización">
                <span class="dot"/>
                <t t-if="store.syncing">Enviando…</t>
                <t t-elif="pending">Pendientes: <t t-esc="pending"/></t>
                <t t-elif="store.online">Al día</t>
                <t t-else="">Sin conexión</t>
            </button>
        </header>`;
    static props = ['title', 'subtitle?', 'onBack?'];

    setup() {
        this.store = useState(state);
        onMounted(() => {
            this.removeBack = this.props.onBack ? pushBack(() => this.props.onBack()) : null;
        });
        onWillUnmount(() => this.removeBack && this.removeBack());
    }
    get pending() {
        return pendingCount(this.store);
    }
    openSync() {
        if (state.screen !== 'sync') {
            state.prevScreen = state.screen;
            state.screen = 'sync';
        }
    }
}

// ---------------------------------------------------------------------------
// GPS
// ---------------------------------------------------------------------------
/* Muestra la lectura del GPS mientras mejora y avisa al padre con onChange:
 *   { reading, ready, error }
 * En modo estricto (check-in) espera una lectura con la precisión mínima hasta el tiempo
 * máximo configurado; después acepta la mejor y la marca «baja precisión».
 * En modo rápido (jornada, check-out) espera como mucho 15 segundos. */
export class GpsCapture extends Component {
    static template = xml`
        <div class="gps" t-att-class="statusClass">
            <div class="gps-icon">◎</div>
            <div class="gps-body">
                <t t-if="ui.error">
                    <strong>Sin ubicación</strong>
                    <span t-esc="ui.error"/>
                </t>
                <t t-elif="!ui.reading">
                    <strong>Buscando su ubicación…</strong>
                    <span>El GPS funciona sin señal, pero bajo techo puede tardar.</span>
                </t>
                <t t-else="">
                    <strong>
                        <t t-if="good">Ubicación lista</t>
                        <t t-elif="ui.ready">Ubicación con baja precisión</t>
                        <t t-else="">Mejorando la precisión… <t t-esc="remaining"/> s</t>
                    </strong>
                    <span>Precisión: ± <t t-esc="Math.round(ui.reading.accuracy)"/> m
                        <t t-if="distanceText"> · A <t t-esc="distanceText"/> del punto</t>
                    </span>
                </t>
            </div>
        </div>`;
    static props = ['onChange', 'strict?', 'distanceTo?'];

    setup() {
        this.ui = useState({ reading: null, ready: false, error: '', elapsed: 0 });
        this.minAccuracy = state.config.min_accuracy_m || 50;
        this.limit = this.props.strict ? (state.config.gps_timeout_s || 60) : QUICK_WAIT_S;
        onMounted(() => {
            this.stop = watchBestPosition((update) => this.onUpdate(update));
            this.timer = setInterval(() => {
                this.ui.elapsed += 1;
                this.evaluate();
            }, 1000);
        });
        onWillUnmount(() => {
            if (this.stop) {
                this.stop();
            }
            clearInterval(this.timer);
        });
    }
    get good() {
        return this.ui.reading && this.ui.reading.accuracy <= this.minAccuracy;
    }
    get remaining() {
        return Math.max(0, this.limit - this.ui.elapsed);
    }
    get statusClass() {
        if (this.ui.error) {
            return 'error';
        }
        if (this.good) {
            return 'good';
        }
        return this.ui.ready ? 'low' : 'searching';
    }
    get distanceText() {
        const target = this.props.distanceTo;
        if (!target || !this.ui.reading) {
            return '';
        }
        return formatDistance(target(this.ui.reading));
    }
    onUpdate(update) {
        if (update.error) {
            this.ui.error = update.error;
        } else {
            this.ui.error = '';
            this.ui.reading = update;
            state.position = { lat: update.lat, lng: update.lng, accuracy: update.accuracy };
        }
        this.evaluate();
    }
    evaluate() {
        const reading = this.ui.reading;
        this.ui.ready = Boolean(reading) && (this.good || this.ui.elapsed >= this.limit);
        this.props.onChange({
            reading: reading ? { ...reading, lowAccuracy: !this.good } : null,
            ready: this.ui.ready,
            error: this.ui.error,
        });
    }
}

// ---------------------------------------------------------------------------
// Cámara
// ---------------------------------------------------------------------------
function loadImage(source) {
    return new Promise((resolve, reject) => {
        const image = new Image();
        image.onload = () => resolve(image);
        image.onerror = reject;
        image.src = source;
    });
}

function scaled(width, height, max) {
    const ratio = Math.min(1, max / Math.max(width, height));
    return [Math.round(width * ratio), Math.round(height * ratio)];
}

/* Reduce la foto, le pone la marca de agua y devuelve { blob, thumb }. */
async function processPhoto(source, sourceWidth, sourceHeight, watermark) {
    const [width, height] = scaled(sourceWidth, sourceHeight, MAX_PHOTO_PX);
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    context.drawImage(source, 0, 0, width, height);

    const lines = (watermark || []).filter(Boolean);
    if (lines.length) {
        const fontSize = Math.max(14, Math.round(width / 42));
        const lineHeight = Math.round(fontSize * 1.35);
        const band = lineHeight * lines.length + fontSize;
        context.fillStyle = 'rgba(0, 0, 0, 0.55)';
        context.fillRect(0, height - band, width, band);
        context.fillStyle = '#ffffff';
        context.font = `600 ${fontSize}px system-ui, sans-serif`;
        context.textBaseline = 'top';
        lines.forEach((line, index) => {
            context.fillText(line, fontSize * 0.7, height - band + fontSize * 0.5 + index * lineHeight, width - fontSize * 1.4);
        });
    }
    const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', 0.8));

    const [thumbWidth, thumbHeight] = scaled(width, height, THUMB_PX);
    const thumbCanvas = document.createElement('canvas');
    thumbCanvas.width = thumbWidth;
    thumbCanvas.height = thumbHeight;
    thumbCanvas.getContext('2d').drawImage(canvas, 0, 0, thumbWidth, thumbHeight);
    return { blob, thumb: thumbCanvas.toDataURL('image/jpeg', 0.6) };
}

/* Cámara a pantalla completa. Toma la foto dentro de la app, sin pasar por la galería.
 * Si el teléfono no deja usar la cámara desde el navegador, cae al selector del sistema
 * y la foto queda marcada para que en Odoo se sepa. */
export class CameraModal extends Component {
    static template = xml`
        <div class="camera">
            <div class="camera-view">
                <video t-ref="video" autoplay="" playsinline="" muted="" t-att-class="{ hidden: ui.fallback }"/>
                <div t-if="ui.fallback" class="camera-fallback">
                    <p t-esc="ui.message"/>
                    <label class="btn primary">
                        Abrir la cámara del teléfono
                        <input type="file" accept="image/*" capture="environment" t-on-change="onFile" hidden=""/>
                    </label>
                </div>
            </div>
            <div class="camera-bar">
                <button class="btn ghost light" t-on-click="props.onClose">Cancelar</button>
                <button t-if="!ui.fallback" class="shutter" t-att-disabled="!ui.ready or ui.busy"
                        t-on-click="capture" aria-label="Tomar foto"/>
                <span class="camera-hint" t-esc="props.title or ''"/>
            </div>
        </div>`;
    static props = ['onShot', 'onClose', 'watermark?', 'title?'];

    setup() {
        this.ui = useState({ ready: false, busy: false, fallback: false, message: '' });
        this.video = useRef('video');
        onMounted(() => {
            this.removeBack = pushBack(() => this.props.onClose());
            this.start();
        });
        onWillUnmount(() => {
            this.removeBack();
            this.stopStream();
        });
    }
    async start() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
            this.useFallback('Este navegador no permite usar la cámara dentro de la app.');
            return;
        }
        try {
            this.stream = await navigator.mediaDevices.getUserMedia({
                video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } },
                audio: false,
            });
            const video = this.video.el;
            video.srcObject = this.stream;
            await video.play();
            this.ui.ready = true;
        } catch (error) {
            this.useFallback('No se pudo abrir la cámara dentro de la app. Revise el permiso de cámara.');
        }
    }
    useFallback(message) {
        this.stopStream();
        this.ui.fallback = true;
        this.ui.message = message;
    }
    stopStream() {
        if (this.stream) {
            this.stream.getTracks().forEach((track) => track.stop());
            this.stream = null;
        }
    }
    watermarkLines() {
        const lines = this.props.watermark ? this.props.watermark() : [];
        const stamp = new Date().toLocaleString('es-CO', {
            year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
        });
        return [stamp, ...lines];
    }
    async capture() {
        const video = this.video.el;
        if (!video || !video.videoWidth) {
            return;
        }
        this.ui.busy = true;
        const shot = await processPhoto(video, video.videoWidth, video.videoHeight, this.watermarkLines());
        this.stopStream();
        this.props.onShot({ ...shot, fromGallery: false });
    }
    async onFile(event) {
        const file = event.target.files && event.target.files[0];
        if (!file) {
            return;
        }
        this.ui.busy = true;
        const url = URL.createObjectURL(file);
        try {
            const image = await loadImage(url);
            const shot = await processPhoto(image, image.naturalWidth, image.naturalHeight, this.watermarkLines());
            this.props.onShot({ ...shot, fromGallery: true });
        } finally {
            URL.revokeObjectURL(url);
        }
    }
}

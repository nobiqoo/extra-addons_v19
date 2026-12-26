import { Component, onMounted, onWillStart, onWillUnmount, useRef, useState } from "@odoo/owl";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { parseCommand } from "./voice_commands";

const SUGGESTIONS = [
    "Arma la oferta inicial con base en los insumos y el diseño base",
    "¿Qué le falta a la propuesta para estar completa?",
    "Compara el precio con ofertas similares que hemos hecho",
    "Ajusta el valor total a $___ sin IVA redistribuyendo los módulos",
    "¿Cómo respondo si el cliente dice que está muy caro?",
    "Redacta el correo para enviar la propuesta",
    "Agenda un seguimiento en 3 días y deja una nota en la oportunidad",
    "Escríbele al cliente en 2 días preguntando cómo va la revisión",
    "Dame la estrategia para cerrar este negocio",
];

const VOICE_HINTS = [
    "«En la página 9 cambia el título por…»",
    "Toca una tarjeta en el PDF y di «quita esto»",
    "«Sube capacitación a 10 millones»",
    "«Deshacer» · «ve a la página 5» · «para»",
];

// Detección de fin de frase cuando el dictado se transcribe en el servidor
const SILENCE_MS = 1400;
const MAX_RECORD_MS = 45000;
const SPEECH_LEVEL = 0.025;

function readPref(key, def) {
    try {
        const v = window.localStorage.getItem(`odone_offer_${key}`);
        return v === null ? def : v === "1";
    } catch {
        return def;
    }
}

function writePref(key, val) {
    try {
        window.localStorage.setItem(`odone_offer_${key}`, val ? "1" : "0");
    } catch {
        // almacenamiento no disponible
    }
}

export class OfferStudio extends Component {
    static template = "odone_ai_offer.OfferStudio";
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.actionService = useService("action");
        this.notification = useService("notification");
        this.dialog = useService("dialog");
        this.offerId = this.props.action.params?.offer_id || this.props.action.context?.active_id;
        this.suggestions = SUGGESTIONS;
        this.voiceHints = VOICE_HINTS;
        this.state = useState({
            data: null, input: "", busy: false, listening: false, previewKey: Date.now(),
            showVersions: false, showReview: false, interim: "", showIdeas: false,
            speakReplies: readPref("speak", false), speaking: false,
            // modo voz: conversación continua sobre el PDF
            voiceMode: false, phase: "idle", heard: "", level: 0,
            currentPage: 1, selection: null, lastHeard: "",
        });
        this.ttsSupported = Boolean(window.speechSynthesis);
        this.recorderSupported = Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
        this.chatRef = useRef("chat");
        this.fileRef = useRef("file");
        this.inputRef = useRef("input");
        this.frameRef = useRef("frame");
        this.pendingFocus = 0;
        this.audio = null;
        const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
        this.browserSR = Boolean(SR);
        if (SR) {
            this.recognition = new SR();
            this.recognition.lang = "es-CO";
            this.recognition.continuous = true;
            this.recognition.interimResults = true;
            this.recognition.onresult = (ev) => {
                let interim = "";
                for (let i = ev.resultIndex; i < ev.results.length; i++) {
                    const res = ev.results[i];
                    if (res.isFinal) {
                        this.addHeard(res[0].transcript.trim());
                    } else {
                        interim += res[0].transcript;
                    }
                }
                this.state.interim = interim;
            };
            this.recognition.onend = () => {
                this.state.listening = false;
                this.state.interim = "";
                this.onUtteranceEnd();
            };
            this.recognition.onerror = (ev) => {
                this.state.listening = false;
                if (ev.error === "not-allowed") {
                    this.notification.add("Permita el uso del micrófono en el navegador.", { type: "warning" });
                    this.state.voiceMode = false;
                }
            };
        }
        onWillStart(() => this.load());
        onMounted(() => this.scrollChat());
        onWillUnmount(() => {
            this.state.voiceMode = false;
            this.stopListening();
            this.stopSpeaking();
        });
    }

    get data() {
        return this.state.data;
    }

    /** Transcripción en el servidor si hay proveedor configurado; si no, la del navegador. */
    get useServerVoice() {
        return Boolean(this.data?.voice?.server && this.recorderSupported);
    }

    get voiceSupported() {
        return this.useServerVoice || this.browserSR;
    }

    get previewUrl() {
        const v = this.data?.version;
        return v ? `/report/html/${this.data.report}/${v.id}?k=${this.state.previewKey}` : "about:blank";
    }

    get phaseLabel() {
        return {
            idle: "Toca el micrófono y habla",
            listening: "Te escucho…",
            transcribing: "Transcribiendo…",
            thinking: "Aplicando el cambio a la propuesta…",
            speaking: "Respondiendo…",
        }[this.state.phase] || "";
    }

    get lastAssistant() {
        const msgs = this.data?.messages || [];
        return [...msgs].reverse().find((m) => m.role !== "user");
    }

    get reviewCount() {
        return (this.data?.review || []).filter((r) => r.level !== "info").length;
    }

    async call(method, args = []) {
        return this.orm.call("odone.offer", method, [[this.offerId], ...args]);
    }

    async load() {
        this.state.data = await this.call("studio_get_data");
    }

    setData(data) {
        const prevVersion = this.state.data?.version?.id;
        this.state.data = data;
        if (data.version?.id !== prevVersion) {
            // las rutas pueden cambiar con la versión nueva: se suelta la selección
            this.state.selection = null;
            const last = [...data.messages].reverse().find((m) => m.role !== "user");
            this.pendingFocus = last?.focus_page || this.state.currentPage;
            this.state.previewKey = Date.now();
        }
        this.scrollChat();
    }

    scrollChat() {
        setTimeout(() => {
            const el = this.chatRef.el;
            if (el) {
                el.scrollTop = el.scrollHeight;
            }
        }, 30);
    }

    // ------------------------------------------------------------------ escuchar
    addHeard(text) {
        if (!text) {
            return;
        }
        if (this.state.voiceMode) {
            this.state.heard = this.state.heard ? `${this.state.heard} ${text}` : text;
        } else {
            const sep = this.state.input && !this.state.input.endsWith(" ") ? " " : "";
            this.state.input += sep + text;
        }
    }

    async startListening() {
        if (this.state.listening || this.state.busy) {
            return;
        }
        this.stopSpeaking();
        if (this.state.voiceMode) {
            this.state.heard = "";
            this.state.phase = "listening";
        }
        if (this.useServerVoice) {
            await this.startRecording();
            return;
        }
        if (!this.recognition) {
            return;
        }
        // en modo voz cada frase se envía al terminar; en dictado se sigue escuchando
        this.recognition.continuous = !this.state.voiceMode;
        try {
            this.state.listening = true;
            this.recognition.start();
        } catch {
            this.state.listening = false;
        }
    }

    stopListening() {
        if (this.mediaRecorder && this.mediaRecorder.state === "recording") {
            this.mediaRecorder.stop();
        } else if (this.recognition && this.state.listening) {
            this.recognition.stop();
        }
    }

    toggleVoice() {
        if (this.state.listening) {
            this.stopListening();
        } else {
            this.startListening();
        }
    }

    async startRecording() {
        let stream;
        try {
            stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        } catch {
            this.notification.add("Permita el uso del micrófono en el navegador.", { type: "warning" });
            this.state.voiceMode = false;
            this.state.phase = "idle";
            return;
        }
        const mime = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4", "audio/webm"]
            .find((m) => window.MediaRecorder.isTypeSupported?.(m)) || "";
        const recorder = new window.MediaRecorder(stream, mime ? { mimeType: mime } : undefined);
        const chunks = [];
        this.mediaRecorder = recorder;
        this.state.listening = true;
        recorder.ondataavailable = (ev) => ev.data.size && chunks.push(ev.data);
        recorder.onstop = async () => {
            stream.getTracks().forEach((t) => t.stop());
            this.stopMeter();
            this.state.listening = false;
            this.state.level = 0;
            if (!chunks.length || !this.spoke) {
                this.onUtteranceEnd();
                return;
            }
            const blob = new Blob(chunks, { type: recorder.mimeType || mime || "audio/webm" });
            if (this.state.voiceMode) {
                this.state.phase = "transcribing";
            }
            const b64 = await new Promise((resolve) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result.split(",")[1]);
                reader.readAsDataURL(blob);
            });
            const res = await this.call("studio_transcribe", [b64, blob.type]);
            if (res.error) {
                this.notification.add(res.error, { type: "danger" });
            } else {
                this.addHeard(res.text);
            }
            this.onUtteranceEnd();
        };
        recorder.start(250);
        this.startMeter(stream);
    }

    /** Nivel del micrófono (para la barra) y corte automático tras un silencio después de hablar. */
    startMeter(stream) {
        this.spoke = false;
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) {
            return;
        }
        this.audioCtx = new Ctx();
        const source = this.audioCtx.createMediaStreamSource(stream);
        const analyser = this.audioCtx.createAnalyser();
        analyser.fftSize = 1024;
        source.connect(analyser);
        const buf = new Float32Array(analyser.fftSize);
        const started = Date.now();
        let lastVoice = Date.now();
        const tick = () => {
            if (!this.mediaRecorder || this.mediaRecorder.state !== "recording") {
                return;
            }
            analyser.getFloatTimeDomainData(buf);
            let sum = 0;
            for (const v of buf) {
                sum += v * v;
            }
            const rms = Math.sqrt(sum / buf.length);
            this.state.level = Math.min(1, rms * 8);
            const now = Date.now();
            if (rms > SPEECH_LEVEL) {
                this.spoke = true;
                lastVoice = now;
            }
            const auto = this.state.voiceMode && this.spoke && now - lastVoice > SILENCE_MS;
            if (auto || now - started > MAX_RECORD_MS) {
                this.mediaRecorder.stop();
                return;
            }
            this.meterFrame = window.requestAnimationFrame(tick);
        };
        this.meterFrame = window.requestAnimationFrame(tick);
    }

    stopMeter() {
        if (this.meterFrame) {
            window.cancelAnimationFrame(this.meterFrame);
        }
        if (this.audioCtx) {
            this.audioCtx.close().catch(() => {});
            this.audioCtx = null;
        }
    }

    /** Terminó una frase: en modo voz se ejecuta el comando o se envía al agente. */
    async onUtteranceEnd() {
        if (!this.state.voiceMode) {
            return;
        }
        const text = (this.state.heard || "").trim();
        this.state.heard = "";
        if (!text) {
            this.state.phase = "idle";
            if (!this.state.busy && !this.state.speaking) {
                this.startListening();
            }
            return;
        }
        this.state.lastHeard = text;
        const cmd = parseCommand(text, { pageCount: this.data.page_count });
        if (cmd) {
            await this.runCommand(cmd);
            return;
        }
        this.state.input = text;
        await this.send({ voice: true });
    }

    async runCommand(cmd) {
        const n = this.data.page_count;
        const goto = (p) => {
            const page = Math.max(1, Math.min(n, p));
            this.jumpToPage(page);
            const info = this.data.pages.find((x) => x.page === page);
            this.say(`Página ${page}${info ? `: ${info.title}` : ""}.`);
        };
        switch (cmd.type) {
            case "undo": {
                this.state.busy = true;
                this.state.phase = "thinking";
                try {
                    this.setData(await this.call("studio_undo"));
                } finally {
                    this.state.busy = false;
                }
                this.say(this.replyText(this.lastAssistant));
                return;
            }
            case "goto":
                return goto(cmd.page);
            case "next":
                return goto(this.state.currentPage + 1);
            case "prev":
                return goto(this.state.currentPage - 1);
            case "pdf":
                this.downloadPdf();
                return this.say("Listo, descargué el PDF.");
            case "apply":
                await this.applyToOrder();
                return;
            case "clear_selection":
                this.clearSelection();
                return this.say("Quité la selección.");
            case "stop":
                this.stopSpeaking();
                this.state.phase = "idle";
                return this.startListening();
            case "exit":
                return this.toggleVoiceMode();
        }
    }

    // ------------------------------------------------------------------ hablar
    toggleSpeak() {
        this.state.speakReplies = !this.state.speakReplies;
        writePref("speak", this.state.speakReplies);
        if (!this.state.speakReplies) {
            this.stopSpeaking();
        }
    }

    /** Texto que se lee: la respuesta del agente y el resumen exacto de cambios que calcula Odoo. */
    replyText(msg) {
        if (!msg) {
            return "";
        }
        const body = (msg.body || "").split("\n\n")[0];
        const changes = (msg.changes || "")
            .split("\n")
            .filter((l) => l && !l.startsWith("Página"))
            .slice(0, 4)
            .join(" ");
        return `${body} ${changes}`.trim();
    }

    cleanSpeech(text) {
        return (text || "")
            .replace(/[\u{1F300}-\u{1FAFF}☀-➿]/gu, "")
            .replace(/[*#_`>|«»]/g, "")
            .replace(/\/[a-z_]+(\/[\w-]+)+/g, "")
            .replace(/\$\s?([\d.]+)/g, "$1 pesos")
            .replace(/→/g, " a ")
            .trim();
    }

    /** Habla y, en modo voz, vuelve a escuchar al terminar. */
    async say(text) {
        const clean = this.cleanSpeech(text);
        const resume = () => {
            this.state.speaking = false;
            this.state.phase = "idle";
            if (this.state.voiceMode && !this.state.busy) {
                this.startListening();
            }
        };
        if (!clean || !(this.state.voiceMode || this.state.speakReplies)) {
            return resume();
        }
        this.stopSpeaking();
        this.state.speaking = true;
        this.state.phase = "speaking";
        if (this.data.voice?.tts) {
            const audio = await this.call("studio_tts", [clean]).catch(() => false);
            if (audio && this.state.speaking) {
                this.audio = new Audio(`data:${audio.mime};base64,${audio.data}`);
                this.audio.onended = this.audio.onerror = resume;
                this.audio.play().catch(resume);
                return;
            }
        }
        const synth = window.speechSynthesis;
        if (!synth) {
            return resume();
        }
        const utter = new SpeechSynthesisUtterance(clean.slice(0, 1200));
        utter.lang = "es-CO";
        const voices = synth.getVoices();
        const voice = voices.find((v) => v.lang === "es-CO") ||
            voices.find((v) => v.lang.startsWith("es-4") || v.lang === "es-MX") ||
            voices.find((v) => v.lang.startsWith("es"));
        if (voice) {
            utter.voice = voice;
        }
        utter.rate = 1.05;
        utter.onend = utter.onerror = resume;
        synth.speak(utter);
    }

    stopSpeaking() {
        if (window.speechSynthesis) {
            window.speechSynthesis.cancel();
        }
        if (this.audio) {
            this.audio.onended = this.audio.onerror = null;
            this.audio.pause();
            this.audio = null;
        }
        this.state.speaking = false;
    }

    toggleVoiceMode() {
        this.state.voiceMode = !this.state.voiceMode;
        if (this.state.voiceMode) {
            this.state.phase = "idle";
            this.startListening();
        } else {
            this.stopListening();
            this.stopSpeaking();
            this.state.phase = "idle";
            this.state.heard = "";
        }
    }

    micClick() {
        if (this.state.speaking) {
            this.stopSpeaking();
            this.startListening();
        } else if (this.state.listening) {
            this.stopListening();
        } else if (!this.state.busy) {
            this.startListening();
        }
    }

    // ------------------------------------------------------------------ vista previa (PDF)
    frameDoc() {
        try {
            return this.frameRef.el?.contentDocument || null;
        } catch {
            return null;
        }
    }

    onPreviewLoad(ev) {
        this.fitPreview(ev);
        const doc = this.frameDoc();
        if (!doc) {
            return;
        }
        const win = doc.defaultView;
        win.addEventListener("scroll", () => this.trackPage(), { passive: true });
        doc.addEventListener("click", (e) => this.onPreviewClick(e));
        const page = this.pendingFocus;
        this.pendingFocus = 0;
        if (page) {
            setTimeout(() => this.jumpToPage(page, true), 60);
        }
    }

    fitPreview() {
        // Escala las páginas al ancho del panel de vista previa
        const frame = this.frameRef.el;
        const doc = this.frameDoc();
        const root = doc && doc.querySelector(".ofx");
        if (!root) {
            return;
        }
        // el cuerpo del reporte usa .container de Bootstrap (ancho máximo): se libera
        Object.assign(doc.body.style, { maxWidth: "none", padding: "0", margin: "0" });
        const zoom = Math.min(1, (frame.clientWidth - 60) / (this.data.page_width || 1270));
        for (const slide of doc.querySelectorAll(".ofx .slide")) {
            slide.style.zoom = zoom;
        }
    }

    trackPage() {
        const doc = this.frameDoc();
        if (!doc) {
            return;
        }
        const limit = doc.defaultView.innerHeight * 0.4;
        let current = 1;
        for (const slide of doc.querySelectorAll(".ofx .slide")) {
            if (slide.getBoundingClientRect().top <= limit) {
                current = parseInt(slide.dataset.page) || current;
            }
        }
        this.state.currentPage = current;
    }

    jumpToPage(page, flash = true) {
        const doc = this.frameDoc();
        const slide = doc?.querySelector(`.ofx .slide[data-page="${page}"]`);
        if (!slide) {
            return;
        }
        slide.scrollIntoView({ block: "start" });
        this.state.currentPage = page;
        if (flash) {
            slide.classList.add("ofx-flash");
            setTimeout(() => slide.classList.remove("ofx-flash"), 1800);
        }
    }

    prevPage() {
        this.jumpToPage(Math.max(1, this.state.currentPage - 1), false);
    }

    nextPage() {
        this.jumpToPage(Math.min(this.data.page_count, this.state.currentPage + 1), false);
    }

    /** Clic en una tarjeta, fila o título del PDF: queda seleccionado y el agente sabe qué es «esto». */
    onPreviewClick(ev) {
        const el = ev.target.closest?.("[data-path]");
        const doc = this.frameDoc();
        if (!el || !doc) {
            return;
        }
        ev.preventDefault();
        doc.querySelectorAll(".ofx-sel").forEach((n) => n.classList.remove("ofx-sel"));
        if (this.state.selection?.path === el.dataset.path) {
            this.state.selection = null;
            return;
        }
        el.classList.add("ofx-sel");
        const slide = el.closest(".slide");
        this.state.selection = {
            path: el.dataset.path,
            label: (el.dataset.label || el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 80),
            page: parseInt(slide?.dataset.page) || this.state.currentPage,
        };
    }

    clearSelection() {
        this.frameDoc()?.querySelectorAll(".ofx-sel").forEach((n) => n.classList.remove("ofx-sel"));
        this.state.selection = null;
    }

    refreshPreview() {
        this.pendingFocus = this.state.currentPage;
        this.state.previewKey = Date.now();
    }

    // ------------------------------------------------------------------ agente
    useSuggestion(text) {
        this.state.input = text;
        this.inputRef.el?.focus();
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey) {
            ev.preventDefault();
            this.send();
        }
    }

    async send({ voice = false } = {}) {
        const text = (this.state.input || "").trim();
        if (!text || this.state.busy) {
            return;
        }
        if (!voice && this.state.listening) {
            this.stopListening();
        }
        this.state.busy = true;
        this.state.input = "";
        if (this.state.voiceMode) {
            this.state.phase = "thinking";
        }
        this.state.data.messages.push({ id: `tmp${Date.now()}`, role: "user", body: (voice ? "🎤 " : "") + text, version: "" });
        this.scrollChat();
        const ctx = { voice, page: this.state.currentPage, selection: this.state.selection };
        let reply = "";
        try {
            this.setData(await this.call("agent_send", [text, ctx]));
            reply = this.replyText(this.lastAssistant);
        } catch (e) {
            reply = e.data?.message || e.message || String(e);
            this.state.data.messages.push({ id: `err${Date.now()}`, role: "error", body: reply });
        } finally {
            this.state.busy = false;
        }
        if (this.state.voiceMode || this.state.speakReplies) {
            this.say(reply);
        } else {
            this.state.phase = "idle";
        }
    }

    async applyPending(messageId) {
        this.state.busy = true;
        try {
            this.setData(await this.call("studio_apply_pending", [messageId]));
        } finally {
            this.state.busy = false;
        }
        this.say(this.replyText(this.lastAssistant));
    }

    async discardPending(messageId) {
        this.setData(await this.call("studio_discard_pending", [messageId]));
    }

    async undo() {
        await this.runCommand({ type: "undo" });
    }

    async followupOp(followupId, op) {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            this.setData(await this.call("studio_followup", [followupId, op]));
        } finally {
            this.state.busy = false;
        }
    }

    async openEmail(messageId) {
        const action = await this.call("studio_open_email", [messageId]);
        await this.actionService.doAction(action, { onClose: () => this.load() });
    }

    openLead() {
        const lead = this.data?.lead;
        if (lead) {
            this.actionService.doAction({
                type: "ir.actions.act_window", res_model: "crm.lead", res_id: lead.id,
                views: [[false, "form"]], target: "current",
            });
        }
    }

    openFile() {
        this.fileRef.el.click();
    }

    async onFile(ev) {
        const files = [...ev.target.files];
        for (const file of files) {
            const b64 = await new Promise((resolve, reject) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result.split(",")[1]);
                reader.onerror = reject;
                reader.readAsDataURL(file);
            });
            this.setData(await this.call("studio_attach", [file.name, b64, file.type]));
        }
        ev.target.value = "";
    }

    async removeInput(id) {
        this.setData(await this.call("studio_remove_input", [id]));
    }

    async restore(versionId) {
        this.state.showVersions = false;
        this.setData(await this.call("studio_restore", [versionId]));
    }

    async setDesign(ev) {
        this.setData(await this.call("studio_set_design", [parseInt(ev.target.value)]));
        // el diseño puede cambiar la orientación: forzar recarga de la vista previa
        this.state.previewKey = Date.now();
    }

    /** Rearma la propuesta con el diseño elegido: orden de secciones, tipos de página y tono (las cifras no cambian). */
    rebuildWithDesign() {
        const design = this.data.designs.find((x) => x.id === this.data.design_id);
        this.dialog.add(ConfirmationDialog, {
            title: "Rearmar con el diseño",
            body: `El agente reorganiza la propuesta según «${design?.name || ""}»: orden de secciones, tipos de página, ` +
                "textos y estilo. Los valores, las fases, el alcance, el plan de pagos y el soporte no cambian. " +
                "Se crea una versión nueva que puedes deshacer.",
            confirmLabel: "Rearmar",
            confirm: async () => {
                this.state.busy = true;
                try {
                    this.setData(await this.call("studio_apply_design", [this.data.design_id, true]));
                } finally {
                    this.state.busy = false;
                }
            },
            cancel: () => {},
        });
    }

    async applyToOrder() {
        if (this.state.busy) {
            return;
        }
        this.state.busy = true;
        try {
            const action = await this.call("action_apply_to_sale_order");
            this.notification.add("Oferta agregada a la cotización.", { type: "success" });
            if (this.state.voiceMode) {
                this.toggleVoiceMode();
            }
            await this.actionService.doAction(action);
        } finally {
            this.state.busy = false;
        }
    }

    downloadPdf() {
        const v = this.data?.version;
        if (v) {
            window.open(`/report/pdf/${this.data.report}/${v.id}`, "_blank");
        }
    }

    openForm() {
        this.actionService.doAction({
            type: "ir.actions.act_window", res_model: "odone.offer", res_id: this.offerId,
            views: [[false, "form"]], target: "current",
        });
    }

    openOrder() {
        const so = this.data?.sale_order;
        if (so) {
            this.actionService.doAction({
                type: "ir.actions.act_window", res_model: "sale.order", res_id: so.id,
                views: [[false, "form"]], target: "current",
            });
        }
    }
}

registry.category("actions").add("odone_offer_studio", OfferStudio);

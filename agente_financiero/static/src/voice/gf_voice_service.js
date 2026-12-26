import { reactive } from "@odoo/owl";
import { isMobileOS } from "@web/core/browser/feature_detection";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { session } from "@web/session";

/**
 * Voice for the Agente Financiero chat, with the speech engines of the browser:
 * dictation (SpeechRecognition) and reading aloud (speechSynthesis). No audio reaches
 * Odoo nor the AI provider: the question is posted as text, marked with the voice mark,
 * and the agent answers in a speakable style.
 */

const SPEAK_KEY = "agente_financiero.voice.speak_answers";
const SILENCE_MS = 2500;
const MAX_LISTEN_MS = 90000;
const CHUNK_SIZE = 200;
const LATIN_LANGS = ["es-co", "es-419", "es-mx", "es-us", "es-ar", "es-cl", "es-pe", "es-ve", "es-ec"];
// Names of the Spanish voices of Edge (Natural), Apple, Google and Android, to prefer a woman's voice
const FEMALE_VOICE = /salome|salomé|paloma|dalia|elvira|helena|laura|luc[ií]a|m[oó]nica|paulina|marisol|sabina|camila|ximena|valentina|elena|abril|larissa|catalina|beatriz|irene|isabela|renata|nuria|esperanza|francisca|soledad|estrella|ver[oó]nica|female|mujer|google español/i;
const MALE_VOICE = /jorge|diego|pablo|ra[uú]l|[aá]lvaro|gonzalo|juan|carlos|gerardo|tom[aá]s|andr[eé]s|alonso|enrique|federico|emilio|mateo|\bmale\b|hombre/i;
// Neural voices: fluent, not robotic
const NATURAL_VOICE = /natural|neural|premium|enhanced|mejorada|online|siri|google/i;

/** Plain text to read aloud from the HTML of a message: no tables, links nor Markdown marks. */
export function speakableText(html) {
    const doc = new DOMParser().parseFromString(html || "", "text/html");
    for (const table of doc.querySelectorAll("table")) {
        table.replaceWith(doc.createTextNode(` ${_t("(la tabla está en el chat)")} `));
    }
    for (const block of doc.querySelectorAll("p, li, br, h1, h2, h3, h4, h5, h6, div")) {
        block.append(doc.createTextNode(". "));
    }
    return (doc.body.textContent || "")
        .replace(/https?:\/\/\S+/g, "")
        .replace(/[*_#`>|~]+/g, " ")
        .replace(/\s*\.\s*(\.\s*)+/g, ". ")
        .replace(/\s+/g, " ")
        .replace(/^[\s.]+/, "")
        .trim();
}

/**
 * Best Spanish voice of the browser: natural voices first, then a woman's voice, then the
 * accent (the language of the user, Latin America, Spain). Null when there is no Spanish voice.
 */
export function pickVoice(voices, lang = "es-CO") {
    const wanted = lang.toLowerCase();
    let best = null;
    let bestScore = -Infinity;
    for (const voice of voices) {
        const code = (voice.lang || "").replace("_", "-").toLowerCase();
        if (!code.startsWith("es")) {
            continue;
        }
        let score = code === wanted ? 20 : LATIN_LANGS.includes(code) ? 15 : code === "es-es" ? 8 : 5;
        if (NATURAL_VOICE.test(voice.name)) {
            score += 30;
        }
        if (FEMALE_VOICE.test(voice.name)) {
            score += 25;
        } else if (MALE_VOICE.test(voice.name)) {
            score -= 40;
        }
        if (score > bestScore) {
            best = voice;
            bestScore = score;
        }
    }
    return best;
}

/** Sentences grouped in chunks: long utterances are cut off by some browsers. */
function chunks(text) {
    const result = [];
    let current = "";
    for (const sentence of text.split(/(?<=[.!?;:])\s+/)) {
        if (current && (current + " " + sentence).length > CHUNK_SIZE) {
            result.push(current);
            current = sentence;
        } else {
            current = current ? `${current} ${sentence}` : sentence;
        }
    }
    if (current) {
        result.push(current);
    }
    return result;
}

export const gfVoiceService = {
    dependencies: ["notification"],
    start(env, { notification }) {
        const config = session.gf_voice || {};
        const getRecognition = () => window.SpeechRecognition || window.webkitSpeechRecognition;
        const synth = window.speechSynthesis;
        const lang = config.lang || "es-CO";
        const mark = config.mark || "🎤";
        const agentPartnerIds = new Set(config.partner_ids || []);

        const state = reactive({
            sttSupported: Boolean(getRecognition()) && agentPartnerIds.size > 0,
            ttsSupported: Boolean(synth) && agentPartnerIds.size > 0,
            listeningThreadId: false,
            transcript: "",
            speakingMessageId: false,
            speakingThreadId: false,
            // thread id → whether the last question of the user in it was dictated (answer expected)
            awaiting: {},
            speakAnswers: browser.localStorage.getItem(SPEAK_KEY) !== "0",
        });
        let recognition = null;
        let voice = null;
        let queue = [];
        let current = null;
        const spoken = new Set();

        if (synth) {
            voice = pickVoice(synth.getVoices(), lang);
            synth.addEventListener?.("voiceschanged", () => (voice = pickVoice(synth.getVoices(), lang)));
        }

        function isVoiceThread(thread) {
            const partner = thread?.correspondent?.partner_id || thread?.correspondent?.persona;
            return (
                thread?.channel_type === "ai_chat" && Boolean(partner) && agentPartnerIds.has(partner.id)
            );
        }

        function isVoiceQuestion(message) {
            return speakableText(message?.body).startsWith(mark);
        }

        // ── Reading aloud ─────────────────────────────────────────────────

        function playNext() {
            const item = queue.shift();
            current = item || null;
            state.speakingMessageId = item ? item.messageId : false;
            state.speakingThreadId = item ? item.threadId : false;
            if (!item) {
                return;
            }
            const parts = chunks(item.text);
            parts.forEach((part, index) => {
                const utterance = new SpeechSynthesisUtterance(part);
                utterance.lang = voice?.lang || lang;
                if (voice) {
                    utterance.voice = voice;
                }
                if (index === parts.length - 1) {
                    utterance.onend = () => {
                        if (current === item) {
                            item.onDone?.(queue.length === 0);
                            playNext();
                        }
                    };
                }
                utterance.onerror = (ev) => {
                    if (current === item && !["interrupted", "canceled"].includes(ev.error)) {
                        playNext();
                    }
                };
                synth.speak(utterance);
            });
        }

        function stopSpeaking() {
            queue = [];
            current = null;
            if (synth && (synth.speaking || synth.pending)) {
                synth.cancel();
            }
            state.speakingMessageId = false;
            state.speakingThreadId = false;
        }

        /**
         * Read a text aloud. With append it waits for the texts already queued; onDone(isLast)
         * runs when it ends on its own, not when it is stopped.
         */
        function speak(text, { messageId = true, threadId = false, onDone, append = false } = {}) {
            if (!synth || !text) {
                return;
            }
            if (!append) {
                stopSpeaking();
            }
            queue.push({ text, messageId, threadId, onDone });
            if (!current) {
                playNext();
            }
        }

        function speakMessage(message, thread = null) {
            stopListening({ cancel: true });
            spoken.add(message.id);
            speak(speakableText(message.body), { messageId: message.id, threadId: thread?.id || false });
        }

        // ── Dictation ─────────────────────────────────────────────────────

        function stopListening({ cancel = false } = {}) {
            if (recognition) {
                recognition.gfCancelled = cancel;
                recognition.stop();
            }
        }

        /** Dictate a question; onText receives it when the user stops talking. */
        function dictate(key, onText) {
            const Recognition = getRecognition();
            if (!Recognition) {
                notification.add(
                    _t("Este navegador no permite dictar. Usa Chrome, Edge o Safari."),
                    { type: "warning" }
                );
                return;
            }
            stopSpeaking();
            stopListening({ cancel: true });
            const rec = new Recognition();
            recognition = rec;
            rec.lang = lang;
            rec.interimResults = true;
            rec.continuous = !isMobileOS();
            rec.maxAlternatives = 1;
            let finalText = "";
            let interimText = "";
            let silenceTimer = null;
            const maxTimer = setTimeout(() => rec.stop(), MAX_LISTEN_MS);
            const armSilence = () => {
                clearTimeout(silenceTimer);
                silenceTimer = setTimeout(() => rec.stop(), SILENCE_MS);
            };
            state.listeningThreadId = key;
            state.transcript = "";
            rec.onresult = (ev) => {
                interimText = "";
                for (let i = ev.resultIndex; i < ev.results.length; i++) {
                    const text = ev.results[i][0].transcript;
                    if (ev.results[i].isFinal) {
                        finalText += text;
                    } else {
                        interimText += text;
                    }
                }
                state.transcript = (finalText + interimText).trim();
                armSilence();
            };
            rec.onerror = (ev) => {
                if (ev.error === "not-allowed" || ev.error === "service-not-allowed") {
                    notification.add(
                        _t("Permite el uso del micrófono en el navegador para hablar con el agente."),
                        { type: "warning" }
                    );
                } else if (ev.error === "network") {
                    notification.add(_t("El dictado necesita conexión a internet."), {
                        type: "warning",
                    });
                }
            };
            rec.onend = async () => {
                clearTimeout(silenceTimer);
                clearTimeout(maxTimer);
                if (recognition === rec) {
                    recognition = null;
                    state.listeningThreadId = false;
                    state.transcript = "";
                }
                const text = (finalText + interimText).trim();
                if (!rec.gfCancelled && text) {
                    await onText(text);
                }
            };
            try {
                rec.start();
            } catch {
                recognition = null;
                state.listeningThreadId = false;
            }
        }

        /** Dictate a question and post it in the chat of the agent, with the voice mark. */
        function listen(thread) {
            dictate(thread.id, (text) => thread.post(`${mark} ${text}`));
        }

        function toggleSpeakAnswers() {
            state.speakAnswers = !state.speakAnswers;
            browser.localStorage.setItem(SPEAK_KEY, state.speakAnswers ? "1" : "0");
            if (!state.speakAnswers) {
                stopSpeaking();
            }
        }

        /**
         * Called with the newest message of a chat each time it changes. The answer of the
         * agent to a question of the user is read aloud when answers by voice are on (in
         * order, if it comes in several messages); after the answer to a dictated question
         * the microphone opens again, for a spoken conversation.
         */
        function onNewestMessage(thread, message) {
            if (!message || !isVoiceThread(thread)) {
                return;
            }
            if (message.isSelfAuthored) {
                // A new question interrupts the reading of the previous answer
                if (current?.threadId === thread.id) {
                    stopSpeaking();
                }
                state.awaiting[thread.id] = isVoiceQuestion(message);
                return;
            }
            if (!(thread.id in state.awaiting) || spoken.has(message.id)) {
                return;
            }
            const byVoice = state.awaiting[thread.id];
            if (!state.ttsSupported || !state.speakAnswers || state.listeningThreadId) {
                delete state.awaiting[thread.id];
                return;
            }
            spoken.add(message.id);
            speak(speakableText(message.body), {
                messageId: message.id,
                threadId: thread.id,
                append: true,
                onDone: (isLast) => {
                    if (!isLast) {
                        return;
                    }
                    // Not stopped meanwhile: the answer is over, and after a dictated question we listen again
                    const pending = thread.id in state.awaiting;
                    delete state.awaiting[thread.id];
                    if (pending && byVoice && state.sttSupported && !state.listeningThreadId) {
                        listen(thread);
                    }
                },
            });
        }

        /**
         * Stop everything the voice is doing: the reading (also what is queued), the microphone
         * and the answers still expected, so an answer that arrives later is not read aloud and
         * the microphone does not open again. With a thread, only when it concerns that chat.
         */
        function stopAll(thread = null) {
            const threadId = thread?.id;
            if (!threadId || current?.threadId === threadId || queue.some((item) => item.threadId === threadId)) {
                stopSpeaking();
            }
            if (!threadId || state.listeningThreadId === threadId) {
                stopListening({ cancel: true });
            }
            for (const id of threadId ? [threadId] : Object.keys(state.awaiting)) {
                delete state.awaiting[id];
            }
        }

        /**
         * Whether there is something to stop in the chat: reading, listening or an answer to read.
         * Components pass their own reactive view of the state so they render again when it changes.
         */
        function isBusy(thread, view = state) {
            return (
                view.speakingThreadId === thread.id ||
                view.listeningThreadId === thread.id ||
                (view.speakAnswers && view.awaiting[thread.id] !== undefined)
            );
        }

        // Closing the tab or the browser, or leaving Odoo, cuts the voice at once
        window.addEventListener("pagehide", () => stopAll());
        window.addEventListener("beforeunload", () => synth?.cancel());
        // Escape stops the voice (only when it is talking or listening, so it does not steal the key)
        window.addEventListener(
            "keydown",
            (ev) => {
                if (ev.key === "Escape" && (state.speakingMessageId || state.listeningThreadId)) {
                    stopAll();
                }
            },
            true
        );

        return {
            state,
            stopAll,
            isBusy,
            mark,
            isVoiceThread,
            dictate,
            listen,
            stopListening,
            speakMessage,
            stopSpeaking,
            toggleSpeakAnswers,
            onNewestMessage,
        };
    },
};

registry.category("services").add("gf_voice", gfVoiceService);

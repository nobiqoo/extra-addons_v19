import { registry } from "@web/core/registry";

/**
 * Voice in the chat of the Agente Financiero, with the microphone and the voice of the
 * browser simulated: dictate from the dashboard, hear the answer, the microphone opens
 * again, turn off the answers by voice and listen to a message on demand.
 */

function installFakes() {
    const fake = (window.__gfVoice = { say: ["¿Cómo vamos este mes?"], spoken: [], recognitions: 0 });
    class FakeRecognition {
        start() {
            fake.recognitions++;
            const text = fake.say.shift();
            if (text) {
                const result = Object.assign([{ transcript: text }], { isFinal: true });
                setTimeout(() => this.onresult?.({ resultIndex: 0, results: [result] }), 50);
            }
        }
        stop() {
            setTimeout(() => this.onend?.(), 0);
        }
    }
    window.SpeechRecognition = window.webkitSpeechRecognition = FakeRecognition;
    // With hold, the reading does not end by itself: the test stops it
    window.speechSynthesis.speak = (utterance) => {
        fake.spoken.push(utterance.text);
        if (!fake.hold) {
            setTimeout(() => utterance.onend?.(), 10);
        }
    };
    const voice = odoo.__WOWL_DEBUG__.root.env.services.gf_voice;
    voice.state.sttSupported = true;
    voice.state.ttsSupported = true;
}

function assertSpoken(fragment) {
    if (!window.__gfVoice.spoken.some((text) => text.includes(fragment))) {
        throw new Error(`Not read aloud: ${fragment} (${JSON.stringify(window.__gfVoice.spoken)})`);
    }
}

registry.category("web_tour.tours").add("agente_financiero_voice_tour", {
    steps: () => [
        {
            content: "Dashboard loaded",
            trigger: ".o_gf_ask",
            run() {
                const background = getComputedStyle(document.querySelector(".o_gf_topbar")).backgroundColor;
                if (["transparent", "rgba(0, 0, 0, 0)"].includes(background)) {
                    throw new Error("The sticky top bar of the dashboard is transparent");
                }
                installFakes();
            },
        },
        {
            content: "Ask by voice from the dashboard",
            trigger: ".o_gf_ask button[title='Preguntar por voz']",
            run: "click",
        },
        {
            content: "The dictated question is posted in the chat with the voice mark",
            trigger: ".o-mail-Message:contains('🎤 ¿Cómo vamos este mes?')",
        },
        {
            content: "The agent answers",
            trigger: ".o-mail-Message:contains('Las ventas de octubre')",
        },
        {
            content: "The answer was read aloud and the microphone opened again",
            trigger: ".o-gf-voice-listening",
            run() {
                assertSpoken("Las ventas de octubre");
                if (window.__gfVoice.recognitions !== 2) {
                    throw new Error(`Expected 2 dictations, got ${window.__gfVoice.recognitions}`);
                }
            },
        },
        {
            content: "Stop listening without saying anything",
            trigger: ".o-gf-voice-listening",
            run: "click",
        },
        {
            content: "Nothing was posted and the microphone is back",
            trigger: ".o-mail-Composer button[title='Preguntar por voz']",
            run() {
                const dictated = [...document.querySelectorAll(".o-mail-Message")].filter((el) =>
                    el.textContent.includes("🎤")
                );
                if (dictated.length !== 1) {
                    throw new Error("An empty dictation was posted");
                }
            },
        },
        {
            content: "Turn off the answers by voice",
            trigger: ".o-mail-Composer button[title='Respuestas en voz: activadas']",
            run: "click",
        },
        {
            content: "Answers by voice are off",
            trigger: ".o-mail-Composer button[title='Respuestas en voz: desactivadas']",
            run() {
                window.__gfVoice.spoken = [];
            },
        },
        {
            content: "Show the actions of the answer",
            trigger: ".o-mail-Message:contains('Las ventas de octubre')",
            run: "hover",
        },
        {
            content: "Listen to the answer on demand",
            trigger: ".o-mail-Message:contains('Las ventas de octubre') button[title='Escuchar']",
            run: "click",
        },
        {
            content: "The answer was read aloud",
            trigger: ".o-mail-Composer button[title='Respuestas en voz: desactivadas']",
            run() {
                assertSpoken("1.204 millones de pesos");
                window.__gfVoice.hold = true;
            },
        },
        {
            content: "Show the actions of the answer again",
            trigger: ".o-mail-Message:contains('Las ventas de octubre')",
            run: "hover",
        },
        {
            content: "Listen to a long answer",
            trigger: ".o-mail-Message:contains('Las ventas de octubre') button[title='Escuchar']",
            run: "click",
        },
        {
            content: "While it talks there is a button to stop it",
            trigger: ".o-mail-Composer button[title='Detener la voz (Esc)']",
            run: "click",
        },
        {
            content: "The voice stopped: no stop button left",
            trigger: ".o-mail-Composer:not(:has(button[title='Detener la voz (Esc)'])) button[title='Preguntar por voz']",
        },
        {
            content: "Show the actions to listen once more",
            trigger: ".o-mail-Message:contains('Las ventas de octubre')",
            run: "hover",
        },
        {
            content: "Listen again",
            trigger: ".o-mail-Message:contains('Las ventas de octubre') button[title='Escuchar']",
            run: "click",
        },
        {
            content: "Escape stops the voice",
            trigger: ".o-mail-Composer button[title='Detener la voz (Esc)']",
            run() {
                document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
            },
        },
        {
            content: "The voice stopped with Escape",
            trigger: ".o-mail-Composer:not(:has(button[title='Detener la voz (Esc)'])) button[title='Preguntar por voz']",
        },
        {
            content: "Listen once more and close the chat",
            trigger: ".o-mail-Message:contains('Las ventas de octubre')",
            run: "hover",
        },
        {
            content: "Listen before closing",
            trigger: ".o-mail-Message:contains('Las ventas de octubre') button[title='Escuchar']",
            run: "click",
        },
        {
            content: "It is talking",
            trigger: ".o-mail-Composer button[title='Detener la voz (Esc)']",
        },
        {
            content: "Close the chat window",
            trigger: ".o-mail-ChatWindow [title*='Close'], .o-mail-ChatWindow [title*='Cerrar']",
            run: "click",
        },
        {
            content: "Closing the chat stopped the voice",
            trigger: "body:not(:has(.o-mail-ChatWindow))",
            run() {
                const voice = odoo.__WOWL_DEBUG__.root.env.services.gf_voice;
                if (voice.state.speakingMessageId) {
                    throw new Error("Still talking after closing the chat");
                }
            },
        },
    ],
});

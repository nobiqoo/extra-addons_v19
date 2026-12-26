import { Component, onWillUnmount, useEffect, useState, xml } from "@odoo/owl";
import { Composer } from "@mail/core/common/composer";
import { ComposerAction, registerComposerAction } from "@mail/core/common/composer_actions";
import { Message } from "@mail/core/common/message";
import { MessageAction, registerMessageAction } from "@mail/core/common/message_actions";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";

/** Voice buttons in the chat with the Agente Financiero (see gf_voice_service). */

const GF_COMPOSER_ACTIONS = ["gf-voice-stop", "gf-voice-start", "gf-voice-listening", "gf-voice-answers"];

function voiceThread({ composer, owner }) {
    const thread = composer?.targetThread;
    return !composer?.message && owner.gfVoice?.isVoiceThread(thread) ? thread : null;
}

class GfVoiceListening extends Component {
    static props = ["state", "onClick"];
    static template = xml`
        <button class="o-gf-voice-listening btn border-0 d-flex align-items-center gap-1 px-2 text-danger"
                t-att-title="title" t-on-click="props.onClick">
            <i class="fa fa-fw fa-circle o-gf-voice-dot"/>
            <span class="o-gf-voice-transcript text-truncate small" t-esc="props.state.transcript or listeningText"/>
        </button>`;
    get title() {
        return _t("Terminar y enviar la pregunta");
    }
    get listeningText() {
        return _t("Te escucho…");
    }
}

registerComposerAction("gf-voice-stop", {
    condition: (params) =>
        Boolean(voiceThread(params)) &&
        params.owner.gfVoiceState.listeningThreadId !== params.composer.targetThread.id &&
        params.owner.gfVoice.isBusy(params.composer.targetThread, params.owner.gfVoiceState),
    btnClass: "text-danger",
    icon: "fa fa-stop-circle",
    name: _t("Detener la voz (Esc)"),
    onSelected: (params) => params.owner.gfVoice.stopAll(params.composer.targetThread),
    sequenceQuick: 4,
});

registerComposerAction("gf-voice-start", {
    condition: (params) =>
        Boolean(voiceThread(params)) &&
        params.owner.gfVoiceState.sttSupported &&
        params.owner.gfVoiceState.listeningThreadId !== params.composer.targetThread.id,
    icon: "fa fa-microphone",
    name: _t("Preguntar por voz"),
    onSelected: (params) => params.owner.gfVoice.listen(voiceThread(params)),
    sequenceQuick: 5,
});

registerComposerAction("gf-voice-listening", {
    component: GfVoiceListening,
    componentProps: ({ owner }) => ({
        state: owner.gfVoiceState,
        onClick: () => owner.gfVoice.stopListening(),
    }),
    condition: (params) =>
        Boolean(voiceThread(params)) &&
        params.owner.gfVoiceState.listeningThreadId === params.composer.targetThread.id,
    sequenceQuick: 5,
});

registerComposerAction("gf-voice-answers", {
    condition: (params) => Boolean(voiceThread(params)) && params.owner.gfVoiceState.ttsSupported,
    icon: ({ owner }) =>
        owner.gfVoiceState.speakAnswers ? "fa fa-volume-up" : "fa fa-volume-off",
    isActive: ({ owner }) => owner.gfVoiceState.speakAnswers,
    name: ({ owner }) =>
        owner.gfVoiceState.speakAnswers
            ? _t("Respuestas en voz: activadas")
            : _t("Respuestas en voz: desactivadas"),
    onSelected: ({ owner }) => owner.gfVoice.toggleSpeakAnswers(),
    sequenceQuick: 6,
});

registerMessageAction("gf-voice-speak", {
    condition: ({ message, owner, thread }) =>
        Boolean(owner.gfVoice?.isVoiceThread(thread)) &&
        owner.gfVoiceState.ttsSupported &&
        !message.isSelfAuthored &&
        !message.isBodyEmpty,
    icon: ({ message, owner }) =>
        owner.gfVoiceState.speakingMessageId === message.id ? "fa fa-stop" : "fa fa-volume-up",
    name: ({ message, owner }) =>
        owner.gfVoiceState.speakingMessageId === message.id ? _t("Detener") : _t("Escuchar"),
    onSelected: ({ message, owner, thread }) => {
        if (owner.gfVoiceState.speakingMessageId === message.id) {
            owner.gfVoice.stopSpeaking();
        } else {
            owner.gfVoice.speakMessage(message, thread);
        }
    },
    sequence: 5,
});

// The ai module hides every extra action in the chats with agents: let ours decide by themselves
patch(ComposerAction.prototype, {
    _condition() {
        if (GF_COMPOSER_ACTIONS.includes(this.id)) {
            return undefined;
        }
        return super._condition(...arguments);
    },
});

patch(MessageAction.prototype, {
    _condition() {
        if (this.id === "gf-voice-speak") {
            return undefined;
        }
        return super._condition(...arguments);
    },
});

patch(Composer.prototype, {
    setup() {
        super.setup(...arguments);
        this.gfVoice = useService("gf_voice");
        this.gfVoiceState = useState(this.gfVoice.state);
        useEffect(
            () => {
                const thread = this.props.composer?.targetThread;
                this.gfVoice.onNewestMessage(thread, thread?.newestPersistentMessage);
            },
            () => [this.props.composer?.targetThread?.newestPersistentMessage?.id]
        );
        // Closing the chat cuts its voice (reading, microphone and the answer still expected)
        onWillUnmount(() => {
            const thread = this.props.composer?.targetThread;
            if (thread && this.gfVoice.isVoiceThread(thread)) {
                this.gfVoice.stopAll(thread);
            }
        });
    },
});

patch(Message.prototype, {
    setup() {
        super.setup(...arguments);
        this.gfVoice = useService("gf_voice");
        this.gfVoiceState = useState(this.gfVoice.state);
    },
});

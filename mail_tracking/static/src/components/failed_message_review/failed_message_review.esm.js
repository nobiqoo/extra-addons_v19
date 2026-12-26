import {useService} from "@web/core/utils/hooks";

const {Component, useState} = owl;

export class FailedMessageReview extends Component {
    static props = ["message"];
    static template = "mail_tracking.FailedMessageReview";

    setup() {
        this.message = useState(this.props.message);
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.store = useService("mail.store");
    }
    async setFailedMessageReviewed() {
        await this.orm.call("mail.message", "set_need_action_done", [
            [this.message.id],
        ]);
    }
    async retryFailedMessage() {
        const result = await this.orm.call("mail.message", "action_retry_failed", [
            [this.message.id],
        ]);
        this.notification.add(result.message, {type: result.type});
        if (result.done) {
            this.message.is_failed_message = false;
            const failedBox = this.store.failed;
            if (failedBox?.messages.some((m) => m.id === this.message.id)) {
                failedBox.counter--;
                failedBox.messages.delete(this.message);
            }
        }
    }
    get thread() {
        return this.props.message.thread;
    }
    get failed_recipients() {
        const error_states = ["error", "rejected", "spam", "bounced", "soft-bounced"];
        return this.message.partner_trackings.filter((message) => {
            return error_states.includes(message.status);
        });
    }
}

import { patch } from "@web/core/utils/patch";
import { session } from "@web/session";
import { FormController } from "@web/views/form/form_controller";
import { FormStatusIndicator } from "@web/views/form/form_status_indicator/form_status_indicator";
import { RecordPresenceAvatars } from "../components/presence_avatars/presence_avatars";

/**
 * The form record to show presence for, or `null`.
 *
 * @param {Object} env env of a form view (it holds the form `model`)
 */
function presenceRecord(env) {
    const record = env.model?.root;
    if (env.inDialog || !record?.resId) {
        return null;
    }
    return session.record_presence?.models?.[record.resModel] ? record : null;
}

/**
 * Editable forms: the avatars live in the status indicator (next to the
 * save / discard buttons). Unlike `web.FormView`, its template is never
 * copied by other modules (`t-inherit-mode="primary"`), so every form gets the
 * avatars, whatever the order in which the asset bundles are loaded.
 *
 * Exposed through prototype getters (rather than `static components`) so that
 * subclasses defined in other modules get it too.
 */
patch(FormStatusIndicator.prototype, {
    get recordPresenceComponent() {
        return RecordPresenceAvatars;
    },
    get recordPresenceRecord() {
        return presenceRecord(this.env);
    },
});

/**
 * Read-only forms (no status indicator): fall back on the control panel slot.
 */
patch(FormController.prototype, {
    get recordPresenceComponent() {
        return RecordPresenceAvatars;
    },
    get recordPresenceRecord() {
        return this.canEdit ? null : presenceRecord(this.env);
    },
});

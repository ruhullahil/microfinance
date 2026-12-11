import { Component, proxy, t, useOnChange, usePlugin, useProps } from "@odoo/owl";
import { Dropdown } from "@web/core/dropdown/dropdown";
import { _t } from "@web/core/l10n/translation";
import { UIPlugin } from "@web/core/ui/ui_plugin";
import { RecordPresencePlugin } from "../../services/record_presence_plugin";

const PALETTE = [
    "#1a73e8", "#e8710a", "#188038", "#d93025", "#9334e6",
    "#00838f", "#c2185b", "#5f6368", "#f9ab00", "#3949ab",
];

/**
 * Google-Sheets-like stack of avatars of the other users viewing the record.
 */
export class RecordPresenceAvatars extends Component {
    static template = "rt_record_live_presence.RecordPresenceAvatars";
    static components = { Dropdown };
    props = useProps({ record: t.object() });
    presence = usePlugin(RecordPresencePlugin);
    ui = usePlugin(UIPlugin);

    setup() {
        this.state = proxy({ watch: null });

        // (Un)register when the displayed record changes (pager, save of a new record...)
        useOnChange(
            () => [this.props.record.resModel, this.props.record.resId],
            (resModel, resId) => {
                if (!resId) {
                    return;
                }
                this.state.watch = this.presence.watch(resModel, resId);
                return () => {
                    this.presence.unwatch(resModel, resId);
                    this.state.watch = null;
                };
            }
        );

        // Tell the others when we start / stop having unsaved changes.
        useOnChange(
            () => [this.props.record.resModel, this.props.record.resId, this.props.record.dirty],
            (resModel, resId, dirty) => {
                if (resId) {
                    this.presence.setEditing(resModel, resId, dirty);
                }
            }
        );
    }

    get maxVisible() {
        return this.ui.isSmall() ? 2 : 4;
    }

    get viewers() {
        return this.state.watch?.viewers || [];
    }

    get visibleViewers() {
        const viewers = this.viewers;
        return viewers.length > this.maxVisible + 1 ? viewers.slice(0, this.maxVisible) : viewers;
    }

    get hiddenViewers() {
        return this.viewers.slice(this.visibleViewers.length);
    }

    get showEditing() {
        return this.presence.showEditing(this.props.record.resModel);
    }

    get summary() {
        const count = this.viewers.length;
        return count === 1
            ? _t("1 other person is viewing this record")
            : _t("%s other people are viewing this record", count);
    }

    avatarUrl(viewer) {
        return `/web/image/res.users/${viewer.user_id}/avatar_128`;
    }

    colorStyle(viewer) {
        return `--o-presence-color: ${PALETTE[viewer.user_id % PALETTE.length]};`;
    }

    tooltip(viewer) {
        const editing = this.showEditing && viewer.is_editing;
        return editing ? _t("%s (editing)", viewer.name) : _t("%s (viewing)", viewer.name);
    }
}

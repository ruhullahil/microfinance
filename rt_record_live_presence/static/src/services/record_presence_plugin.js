import { onWillDestroy, Plugin, proxy, useListener, usePlugin } from "@odoo/owl";
import { BusPlugin } from "@bus/services/bus_plugin";
import { browser } from "@web/core/browser/browser";
import { rpc } from "@web/core/network/rpc";
import { services } from "@web/core/services";
import { user } from "@web/core/user";
import { session } from "@web/session";

export const PRESENCE_NOTIFICATION = "record_presence/update";

function makeTabId() {
    if (browser.crypto?.randomUUID) {
        return browser.crypto.randomUUID();
    }
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}

const keyOf = (resModel, resId) => `${resModel},${resId}`;
const channelOf = (resModel, resId) => `record_presence:${resModel}:${resId}`;

/**
 * Live record presence.
 *
 * Network budget per browser tab:
 *  - 1 `join` RPC when a configured record is opened,
 *  - 1 `leave` RPC when it is closed (keepalive fetch on page unload),
 *  - 1 `editing` RPC when the record switches between clean/dirty,
 *  - 1 `heartbeat` RPC every N seconds for *all* records of the tab, only while
 *    at least one configured record is open.
 * Everything else (other users joining / leaving / editing) is pushed by the
 * server over the already open websocket. Non-configured models cost nothing.
 */
export class RecordPresencePlugin extends Plugin {
    bus = usePlugin(BusPlugin);
    config = session.record_presence || { models: {}, heartbeat: 60 };
    tabId = makeTabId();
    /**
     * @private
     * @type {Map<string, {resModel: string, resId: number, refCount: number, isEditing: boolean, state: {viewers: Object[]}}>}
     */
    watches = new Map();
    /** @private */
    heartbeatTimer = null;

    setup() {
        // Push channel: full viewer list of a record each time it changes.
        const unsubscribe = this.bus.subscribe(PRESENCE_NOTIFICATION, (payload) => {
            const watch = this.watches.get(keyOf(payload.res_model, payload.res_id));
            if (watch) {
                this.applyViewers(watch, payload.viewers);
            }
        });
        // Websocket was down: notifications may have been missed, resync once.
        useListener(this.bus, "BUS:RECONNECT", () => this.heartbeat());
        useListener(browser, "pagehide", () => {
            this.sendLeave(
                [...this.watches.values()].map((w) => [w.resModel, w.resId]),
                { keepalive: true }
            );
        });
        useListener(browser, "pageshow", (ev) => {
            // Page restored from the back/forward cache: we said goodbye on
            // pagehide, so register again (heartbeat re-creates the rows).
            if (ev.persisted) {
                this.heartbeat();
            }
        });
        onWillDestroy(() => {
            unsubscribe();
            this.stopHeartbeat();
        });
    }

    isEnabled(resModel) {
        return Boolean(this.config.models?.[resModel]);
    }

    showEditing(resModel) {
        return Boolean(this.config.models?.[resModel]?.show_editing);
    }

    /**
     * Start tracking a record. Returns a reactive `{ viewers }` object
     * containing the *other* users currently viewing it.
     */
    watch(resModel, resId) {
        if (!this.isEnabled(resModel) || !resId) {
            return null;
        }
        const key = keyOf(resModel, resId);
        let watch = this.watches.get(key);
        if (watch) {
            watch.refCount++;
            return watch.state;
        }
        watch = {
            resModel,
            resId,
            refCount: 1,
            isEditing: false,
            state: proxy({ viewers: [] }),
        };
        this.watches.set(key, watch);
        this.bus.addChannel(channelOf(resModel, resId));
        this.join(watch);
        this.startHeartbeat();
        return watch.state;
    }

    unwatch(resModel, resId) {
        const key = keyOf(resModel, resId);
        const watch = this.watches.get(key);
        if (!watch || --watch.refCount > 0) {
            return;
        }
        this.watches.delete(key);
        this.bus.deleteChannel(channelOf(resModel, resId));
        this.sendLeave([[resModel, resId]]);
        if (!this.watches.size) {
            this.stopHeartbeat();
        }
    }

    setEditing(resModel, resId, isEditing) {
        const watch = this.watches.get(keyOf(resModel, resId));
        isEditing = Boolean(isEditing);
        if (!watch || watch.isEditing === isEditing) {
            return;
        }
        watch.isEditing = isEditing;
        if (!this.showEditing(resModel)) {
            return;
        }
        rpc(
            "/record_presence/editing",
            { res_model: resModel, res_id: resId, tab_id: this.tabId, is_editing: isEditing },
            { silent: true }
        ).catch(() => {});
    }

    /** @private */
    applyViewers(watch, viewers) {
        watch.state.viewers = (viewers || []).filter((v) => v.user_id !== user.userId);
    }

    /** @private */
    isCurrent(watch) {
        return this.watches.get(keyOf(watch.resModel, watch.resId)) === watch;
    }

    /** @private */
    async join(watch) {
        try {
            const viewers = await rpc(
                "/record_presence/join",
                {
                    res_model: watch.resModel,
                    res_id: watch.resId,
                    tab_id: this.tabId,
                    is_editing: watch.isEditing,
                },
                { silent: true }
            );
            if (this.isCurrent(watch)) {
                this.applyViewers(watch, viewers);
            }
        } catch {
            // Presence is best effort: never bother the user with it.
        }
    }

    /** @private */
    sendLeave(records, { keepalive = false } = {}) {
        if (!records.length) {
            return;
        }
        const params = { tab_id: this.tabId, records };
        if (!keepalive) {
            rpc("/record_presence/leave", params, { silent: true }).catch(() => {});
            return;
        }
        // During page unload a regular XHR may be cancelled: use a
        // keepalive fetch with a hand made JSON-RPC payload.
        try {
            browser.fetch("/record_presence/leave", {
                method: "POST",
                keepalive: true,
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ jsonrpc: "2.0", method: "call", id: 0, params }),
            });
        } catch {
            // ignore
        }
    }

    /** @private */
    async heartbeat() {
        if (!this.watches.size) {
            return;
        }
        const records = [...this.watches.values()].map((w) => [w.resModel, w.resId, w.isEditing]);
        try {
            const result = await rpc(
                "/record_presence/heartbeat",
                { tab_id: this.tabId, records },
                { silent: true }
            );
            for (const [key, viewers] of Object.entries(result || {})) {
                const watch = this.watches.get(key);
                if (watch) {
                    this.applyViewers(watch, viewers);
                }
            }
        } catch {
            // ignore
        }
    }

    /** @private */
    startHeartbeat() {
        if (!this.heartbeatTimer) {
            this.heartbeatTimer = browser.setInterval(
                () => this.heartbeat(),
                (this.config.heartbeat || 60) * 1000
            );
        }
    }

    /** @private */
    stopHeartbeat() {
        if (this.heartbeatTimer) {
            browser.clearInterval(this.heartbeatTimer);
            this.heartbeatTimer = null;
        }
    }
}

services.add(RecordPresencePlugin);

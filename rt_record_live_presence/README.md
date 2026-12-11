# Live Record Presence (Odoo 20)

Shows who else has the same record open on its form view, the way Google Docs and Sheets do.
Typical use: a helpdesk team picks tickets from a shared list; without this module two agents can
open and work the same ticket without knowing it (duplicate answers, overwritten edits).
Avatars are pushed in real time over Odoo's websocket bus. A pencil badge with a pulsing ring
marks users who have unsaved changes.

## 1. Functional behaviour

| Where | What |
|---|---|
| Settings › General Settings › **Live Record Presence** | Number of enabled models, **Configure Models** button, heartbeat (seconds) |
| Settings › Technical › Live Presence › **Live Presence Models** | Editable list: model, *Show editing indicator*, active toggle |
| Settings › Technical › Live Presence › **Live Viewers** (debug mode) | Current viewer rows, for support |
| Form view of an enabled model | Avatar stack next to the record title (after the save / discard buttons). Up to 4 avatars, then a "+N" dropdown. Tooltip shows "Name (viewing/editing)". The current user is never shown. |

Rules:
- It appears only on **form views**, only for **configured models**, and only for records that are already saved (it does not appear on a new, unsaved record or inside dialogs).
- Several tabs of the same user count as one avatar.
- Users must reload the browser after the model list changes, because the list is shipped in `session_info`.
- Only internal users take part. A user only receives presence for records they can **read**.

## 2. Architecture

```
 Browser tab (FormController patch)                 Odoo server
 ──────────────────────────────────                 ───────────────────────────────
 open record ─► bus.addChannel("record_presence:M:ID") ─► ir.websocket._build_bus_channel_list
                                                          checks model enabled + read access
                                                          → channel (record, "record_presence")
             ─► POST /record_presence/join ───────────►  upsert record_presence row
                ◄─ current viewers                       bus.bus._sendone(full viewer list)
 other users ◄══════════ websocket push: record_presence/update {res_model,res_id,viewers}
 form dirty  ─► POST /record_presence/editing ────────►  update flag (only if changed) + push
 every 60s   ─► POST /record_presence/heartbeat ──────►  refresh last_seen for ALL records of
                ◄─ viewers of each record (self-heal)    the tab, re-create GC'd rows
 close/leave ─► POST /record_presence/leave (keepalive fetch on pagehide) ─► delete + push
                                                    cron (2 min): delete stale rows + push
```

### Why the server load stays low
1. **Nothing at all happens for models that are not configured.** The config arrives with `session_info`, so the client never makes a request to ask.
2. **Pushed, not polled.** Other users' changes come over the websocket that is already open (the SharedWorker shares it between tabs).
3. **One heartbeat per tab, not per record.** The heartbeat only runs while a configured record is open.
4. **Raw SQL upserts** on a table without log columns (`_log_access = False`). Each join, heartbeat or leave is a single indexed statement.
5. **Editing RPCs fire only when the state changes** (clean→dirty and dirty→clean), not on every keystroke.
6. **Each notification carries the full viewer list**, so applying it twice is harmless and the last one received is always correct. Lost or out-of-order messages are corrected by the next heartbeat.
7. The model config lookup is held in an `api.ormcache`, cleared automatically on any change of the config (`_clear_cache_name = "default"`).

### Security
- Clients cannot subscribe to raw string channels. `ir.websocket._build_bus_channel_list` replaces `record_presence:<model>:<id>` with a record-based channel, but only after `has_access("read")`. This is the same pattern `mail` uses for presence.
- Users have no ACL on `record.presence`. The controller checks read access on the *target record*, and every write is scoped in SQL to `env.uid`, so a user cannot delete another user's rows.
- Only the user's name and avatar are exposed, and only to people who can read the record.

## 3. Technical map

| File | Role |
|---|---|
| `models/record_presence_model.py` | Config model + cached `_get_presence_config()` |
| `models/record_presence.py` | Viewer rows, upsert/leave/heartbeat, `_get_viewers`, `_broadcast`, GC cron |
| `models/ir_websocket.py` | Secure channel subscription |
| `models/ir_http.py` | `session_info["record_presence"] = {models, heartbeat}` |
| `controllers/main.py` | `/record_presence/{join,editing,leave,heartbeat}` (jsonrpc, auth=user) |
| `security/ir.access.csv` | Odoo 20 access rights (`ir.access`, replaces `ir.model.access`) |
| `static/src/services/record_presence_plugin.js` | Owl 3 plugin (`services.add`): bus subscription, ref-counted watches, heartbeat, unload, bfcache, reconnect |
| `static/src/components/presence_avatars/*` | Avatar stack (Owl 3: `useProps`, `usePlugin`, `proxy`, `useOnChange`) + SCSS |
| `static/src/form/*` | Where the avatars are mounted, see "Hook point" below |
| `static/description/*` | Odoo App Store page (`index.html`), icon, banner and screenshots |

### Hook point (why not only `web.FormView`)
Some modules make a *primary copy* of `web.FormView` (for example `resource.FormViewWithHtmlExpander`,
used by project tasks). Odoo 20 resolves template inheritance by asset-bundle order, so a copy made by a
module loaded after this one never receives our `web.FormView` extension. The avatars are therefore
rendered by an extension of `web.FormStatusIndicator`, which nobody copies, and get the record from the
form's `env.model.root`. The status indicator only exists on editable forms, so read-only forms fall back
on the `web.FormView` control-panel slot (`FormController.recordPresenceRecord` returns `null` when the
form can be edited, so the avatars are never rendered twice).

## 4. Edge cases handled
- **Pager / save of a new record**: the effect depends on `(resModel, resId)`, so the tab leaves the old record and joins the new one.
- **Same record open twice in one tab**: watches are ref-counted.
- **Browser crash, laptop sleep, network loss**: rows expire after about 2 heartbeats plus 15 s. The cron removes them and pushes the update. The heartbeat re-creates the tab's row when the machine wakes up.
- **Websocket reconnect**: an immediate heartbeat resyncs everything.
- **Back/forward cache**: on `pageshow` (persisted) the tab registers again.
- **Multi-company**: access is checked against all companies of the user.

## 5. Tests
`odoo-bin -d <db> -i rt_record_live_presence --test-tags /rt_record_live_presence` (browser tests need Chrome)
- `test_record_presence.py`: config cache, join/leave, tab merging, editing flag, access, websocket channel filtering, heartbeat and GC.
- `test_ui.py` (headless Chrome): another user's avatar renders, the editing flag reaches the server when the form gets dirty, and it clears after save. `test_avatars_on_copied_form_template` checks a form whose template is a primary copy (project task); it is skipped when `project` is not installed.
- `test_e2e_multi_user.py`: **end-to-end, two users at the same time.** Alice works in headless Chrome; Bob is a second, independent HTTP client with his own session, running in a thread. Bob opens the ticket → Alice's browser shows his avatar; Alice types → Bob's client sees `is_editing`; Bob edits → Alice gets the pencil badge; Alice discards, Bob leaves → his avatar disappears. The heartbeat is set to 10 minutes, so every step can only pass through a real-time websocket push.

## 6. Porting notes (Odoo 19 → 20)
- `ir.model.access` is gone: access rights are in `security/ir.access.csv` (`ir.access`, operations as `crud` letters).
- `ir.websocket._prepare_subscribe_data` now returns channels already normalised by `channel_with_db`; the override moved to `_build_bus_channel_list`.
- `ir.config_parameter.get_param` → `get_int`; `tools.ormcache` → `api.ormcache` + `_clear_cache_name`.
- Web client on Owl 3: services are `Plugin`s (`usePlugin(BusPlugin)` instead of `bus_service`), a component with `static props` throws (use `useProps`), `useState`/`reactive` → `proxy`, `useEffect(fn, deps)` → `useOnChange`, templates use `this.` and `t-out`, Font Awesome is replaced by `<i class="oi" data-icon="..."/>`.

## 7. Possible next steps
- "Record was modified by X, reload?" banner when another viewer saves (hook on `write` and push on the same channel).
- Field-level presence (a colored outline on the field another user is editing).
- Optional presence on list or kanban views (count badge per record).
- Remove a user's rows instantly on `ir.websocket._on_websocket_closed`, keyed by session.

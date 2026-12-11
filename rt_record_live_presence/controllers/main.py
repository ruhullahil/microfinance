from odoo.http import Controller, request, route

MAX_TAB_ID_LEN = 64
MAX_RECORDS_PER_CALL = 50


def _valid_tab_id(tab_id):
    return isinstance(tab_id, str) and 0 < len(tab_id) <= MAX_TAB_ID_LEN


class RecordPresenceController(Controller):
    """Tiny JSON-RPC API used by the form view. All writes are done as sudo on
    ``record.presence`` after checking that the current (internal) user can
    read the target record."""

    def _presence(self):
        user = request.env.user
        if not user._is_internal():
            return None
        # No sudo on purpose: ``_get_target_record`` must check read access as
        # the real user. Writes on the technical table are raw SQL scoped to
        # ``env.uid``, so users need no ACL on ``record.presence``.
        return request.env["record.presence"]

    @route("/record_presence/join", type="jsonrpc", auth="user")
    def join(self, res_model, res_id, tab_id, is_editing=False):
        Presence = self._presence()
        if Presence is None or not _valid_tab_id(tab_id):
            return []
        record = Presence._get_target_record(res_model, res_id)
        if not record:
            return []
        return Presence._join(record, tab_id, is_editing)

    @route("/record_presence/editing", type="jsonrpc", auth="user")
    def editing(self, res_model, res_id, tab_id, is_editing):
        Presence = self._presence()
        if Presence is None or not _valid_tab_id(tab_id):
            return False
        record = Presence._get_target_record(res_model, res_id)
        if record:
            Presence._set_editing(record, tab_id, is_editing)
        return True

    @route("/record_presence/leave", type="jsonrpc", auth="user")
    def leave(self, tab_id, records):
        Presence = self._presence()
        if Presence is None or not _valid_tab_id(tab_id) or not isinstance(records, list):
            return False
        targets = [
            (rec[0], rec[1]) for rec in records[:MAX_RECORDS_PER_CALL]
            if isinstance(rec, list) and len(rec) >= 2
            and isinstance(rec[0], str) and isinstance(rec[1], int)
        ]
        Presence._leave(tab_id, targets)
        return True

    @route("/record_presence/heartbeat", type="jsonrpc", auth="user")
    def heartbeat(self, tab_id, records):
        """``records``: ``[[model, id, is_editing], ...]`` currently displayed by the tab."""
        Presence = self._presence()
        if Presence is None or not _valid_tab_id(tab_id) or not isinstance(records, list):
            return {}
        targets = []
        for rec in records[:MAX_RECORDS_PER_CALL]:
            if not isinstance(rec, list) or len(rec) < 2:
                continue
            record = Presence._get_target_record(rec[0], rec[1])
            if record:
                targets.append((record, bool(rec[2]) if len(rec) > 2 else False))
        return Presence._heartbeat(tab_id, targets)

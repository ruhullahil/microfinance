import logging
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models
from odoo.tools import SQL

_logger = logging.getLogger(__name__)

BUS_SUBCHANNEL = "record_presence"
BUS_NOTIFICATION = "record_presence/update"
DEFAULT_HEARTBEAT = 60  # seconds
MIN_HEARTBEAT = 15


class RecordPresence(models.Model):
    """One row = one browser tab currently displaying one record in a form view.

    Rows are written through raw SQL upserts (no ORM log columns, no
    recomputation) to keep the cost of a join / heartbeat as small as possible.
    Users never access this model directly: everything goes through the
    controller which checks access on the *target record*.
    """

    _name = "record.presence"
    _description = "Live Record Viewer"
    _log_access = False
    _order = "id"

    res_model = fields.Char("Model", required=True)
    res_id = fields.Many2oneReference("Record ID", model_field="res_model", required=True)
    user_id = fields.Many2one("res.users", required=True, ondelete="cascade", index=True)
    tab_id = fields.Char("Browser tab", required=True)
    is_editing = fields.Boolean()
    joined_at = fields.Datetime(required=True, default=fields.Datetime.now)
    last_seen = fields.Datetime(required=True, default=fields.Datetime.now, index=True)

    _res_model_res_id_idx = models.Index("(res_model, res_id)")
    _tab_record_unique = models.Constraint(
        "UNIQUE(tab_id, res_model, res_id)",
        "A browser tab can only be registered once per record.",
    )

    # ------------------------------------------------------------------
    # Timings
    # ------------------------------------------------------------------

    @api.model
    def _get_heartbeat_interval(self):
        # sudo: ir.config_parameter - reading a non-sensitive timing setting.
        value = self.env["ir.config_parameter"].sudo().get_int(
            "record_presence.heartbeat_interval", DEFAULT_HEARTBEAT
        )
        return max(value, MIN_HEARTBEAT)

    @api.model
    def _get_stale_cutoff(self):
        """A viewer that missed two heartbeats (+ margin) is considered gone."""
        return fields.Datetime.now() - timedelta(seconds=self._get_heartbeat_interval() * 2 + 15)

    # ------------------------------------------------------------------
    # Access helpers
    # ------------------------------------------------------------------

    @api.model
    def _get_target_record(self, res_model, res_id, check_access=True):
        """Return the record if presence is enabled for it and the current
        user can read it, otherwise an empty recordset / ``None``."""
        if not isinstance(res_model, str) or not isinstance(res_id, int) or res_id <= 0:
            return None
        if res_model not in self.env or not self.env["record.presence.model"]._is_enabled(res_model):
            return None
        user = self.env.user
        # Check against all the companies of the user: the record may belong
        # to a company that is enabled in the browser but not the current one.
        record = (
            self.env[res_model]
            .with_context(allowed_company_ids=user.company_ids.ids, active_test=False)
            .browse(res_id)
        )
        if not record.exists():
            return None
        if check_access and not record.has_access("read"):
            return None
        return record

    # ------------------------------------------------------------------
    # Write API (called by the controller, current user only)
    # ------------------------------------------------------------------

    @api.model
    def _upsert(self, record, tab_id, is_editing=None):
        """Insert or refresh the row of ``tab_id`` on ``record``.

        :return: True if a row was created (i.e. the other viewers must be
            notified), False if it was only refreshed.
        """
        self.flush_model()
        now = fields.Datetime.now()
        editing_update = (
            SQL("is_editing = EXCLUDED.is_editing,") if is_editing is not None else SQL("")
        )
        self.env.cr.execute(SQL(
            """
            INSERT INTO record_presence
                        (res_model, res_id, user_id, tab_id, is_editing, joined_at, last_seen)
                 VALUES (%(res_model)s, %(res_id)s, %(user_id)s, %(tab_id)s, %(is_editing)s, %(now)s, %(now)s)
            ON CONFLICT (tab_id, res_model, res_id) DO UPDATE
                    SET %(editing_update)s
                        user_id = EXCLUDED.user_id,
                        last_seen = EXCLUDED.last_seen
              RETURNING (xmax = 0) AS inserted
            """,
            res_model=record._name,
            res_id=record.id,
            user_id=self.env.uid,
            tab_id=tab_id,
            is_editing=bool(is_editing),
            now=now,
            editing_update=editing_update,
        ))
        inserted = self.env.cr.fetchone()[0]
        self.invalidate_model()
        return inserted

    @api.model
    def _join(self, record, tab_id, is_editing=False):
        self._upsert(record, tab_id, is_editing)
        # Always broadcast on join: the joiner's editing flag may have changed
        # and late subscribers get a fresh full state.
        self._broadcast(record._name, record.id)
        return self._get_viewers(record._name, record.id)

    @api.model
    def _set_editing(self, record, tab_id, is_editing):
        self.flush_model()
        self.env.cr.execute(SQL(
            """
            UPDATE record_presence
               SET is_editing = %(is_editing)s, last_seen = %(now)s
             WHERE tab_id = %(tab_id)s AND res_model = %(res_model)s
               AND res_id = %(res_id)s AND user_id = %(uid)s
               AND is_editing IS DISTINCT FROM %(is_editing)s
            """,
            is_editing=bool(is_editing),
            now=fields.Datetime.now(),
            tab_id=tab_id,
            res_model=record._name,
            res_id=record.id,
            uid=self.env.uid,
        ))
        if self.env.cr.rowcount:
            self.invalidate_model()
            self._broadcast(record._name, record.id)

    @api.model
    def _leave(self, tab_id, targets):
        """Remove the rows of ``tab_id`` for the given ``[(model, id), ...]``.

        No access check on the target record is needed: we only ever delete
        rows belonging to the current user.
        """
        if not targets:
            return
        self.flush_model()
        pairs = SQL(", ").join(SQL("(%s, %s)", model, res_id) for model, res_id in targets)
        self.env.cr.execute(SQL(
            """
            DELETE FROM record_presence
                  WHERE tab_id = %(tab_id)s AND user_id = %(uid)s
                    AND (res_model, res_id) IN (%(pairs)s)
              RETURNING res_model, res_id
            """,
            tab_id=tab_id,
            uid=self.env.uid,
            pairs=pairs,
        ))
        removed = set(self.env.cr.fetchall())
        if removed:
            self.invalidate_model()
        for res_model, res_id in removed:
            self._broadcast(res_model, res_id)

    @api.model
    def _heartbeat(self, tab_id, records):
        """Refresh ``last_seen`` of every record displayed by the tab.

        Re-creates rows that may have been garbage-collected (laptop asleep,
        network loss...) and returns the current viewers of each record so
        that clients self-heal from any notification they could have missed.
        """
        result = {}
        for record, is_editing in records:
            if self._upsert(record, tab_id, is_editing):
                self._broadcast(record._name, record.id)
            result[f"{record._name},{record.id}"] = self._get_viewers(record._name, record.id)
        return result

    # ------------------------------------------------------------------
    # Read / notify
    # ------------------------------------------------------------------

    @api.model
    def _get_viewers(self, res_model, res_id):
        """Current viewers of a record, one entry per user (tabs merged)."""
        self.flush_model()
        self.env.cr.execute(SQL(
            """
              SELECT user_id, bool_or(is_editing), min(joined_at), count(*)
                FROM record_presence
               WHERE res_model = %(res_model)s AND res_id = %(res_id)s
                 AND last_seen >= %(cutoff)s
            GROUP BY user_id
            ORDER BY min(joined_at), user_id
            """,
            res_model=res_model,
            res_id=res_id,
            cutoff=self._get_stale_cutoff(),
        ))
        rows = self.env.cr.fetchall()
        if not rows:
            return []
        # sudo: res.users - only name / partner of users viewing a record the
        # requester is allowed to read.
        users = self.env["res.users"].sudo().browse([row[0] for row in rows])
        users_by_id = {user.id: user for user in users.exists()}
        viewers = []
        for user_id, is_editing, joined_at, tab_count in rows:
            user = users_by_id.get(user_id)
            if not user:
                continue
            viewers.append({
                "user_id": user.id,
                "partner_id": user.partner_id.id,
                "name": user.name,
                "is_editing": bool(is_editing),
                "joined_at": fields.Datetime.to_string(joined_at),
                "tab_count": tab_count,
            })
        return viewers

    @api.model
    def _broadcast(self, res_model, res_id):
        """Push the full viewer list of a record to everybody watching it.

        The full list (not a delta) is sent so that notifications are
        idempotent: the last one received is always the truth.
        """
        if res_model not in self.env:
            return
        record = self.env[res_model].browse(res_id)
        self.env["bus.bus"]._sendone(
            (record, BUS_SUBCHANNEL),
            BUS_NOTIFICATION,
            {
                "res_model": res_model,
                "res_id": res_id,
                "viewers": self._get_viewers(res_model, res_id),
            },
        )

    # ------------------------------------------------------------------
    # Garbage collection
    # ------------------------------------------------------------------

    @api.model
    def _gc_stale_presence(self):
        """Cron: drop viewers whose tab died without saying goodbye."""
        self.flush_model()
        self.env.cr.execute(SQL(
            """
            DELETE FROM record_presence
                  WHERE last_seen < %(cutoff)s
              RETURNING res_model, res_id
            """,
            cutoff=self._get_stale_cutoff(),
        ))
        affected = set(self.env.cr.fetchall())
        if not affected:
            return
        self.invalidate_model()
        _logger.debug("record_presence: removed stale viewers on %s records", len(affected))
        by_model = defaultdict(list)
        for res_model, res_id in affected:
            by_model[res_model].append(res_id)
        for res_model, res_ids in by_model.items():
            for res_id in res_ids:
                self._broadcast(res_model, res_id)

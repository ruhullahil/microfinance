from datetime import timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.rt_record_live_presence.models.record_presence import BUS_NOTIFICATION


@tagged("post_install", "-at_install")
class TestRecordPresence(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user_a = new_test_user(cls.env, login="presence_a", groups="base.group_user")
        cls.user_b = new_test_user(cls.env, login="presence_b", groups="base.group_user")
        cls.partner = cls.env["res.partner"].create({"name": "Presence target"})
        cls.env["record.presence.model"].with_context(active_test=False).search([]).unlink()
        cls.env["record.presence.model"].create([
            {"model_id": cls.env["ir.model"]._get_id("res.partner")},
            # enabled but not readable by internal users
            {"model_id": cls.env["ir.model"]._get_id("ir.config_parameter")},
        ])

    def _presence(self, user):
        return self.env["record.presence"].with_user(user)

    def _bus_values(self):
        # Odoo 20 queues ``(channel, notification_type, payload)`` tuples.
        return [
            v for v in self.env.cr.precommit.data.get("bus.bus.values", [])
            if v[1] == BUS_NOTIFICATION
        ]

    def test_config_cache(self):
        config = self.env["record.presence.model"]._get_presence_config()
        self.assertIn("res.partner", config)
        self.assertNotIn("res.users", config)
        conf = self.env["record.presence.model"].create({
            "model_id": self.env["ir.model"]._get_id("res.users"),
        })
        self.assertIn("res.users", self.env["record.presence.model"]._get_presence_config())
        conf.active = False
        self.assertNotIn("res.users", self.env["record.presence.model"]._get_presence_config())

    def test_join_and_leave(self):
        Pa, Pb = self._presence(self.user_a), self._presence(self.user_b)
        record_a = Pa._get_target_record("res.partner", self.partner.id)
        viewers = Pa._join(record_a, "tab-a")
        self.assertEqual([v["user_id"] for v in viewers], [self.user_a.id])
        self.assertTrue(self._bus_values(), "joining must notify the other viewers")

        record_b = Pb._get_target_record("res.partner", self.partner.id)
        viewers = Pb._join(record_b, "tab-b1", is_editing=True)
        Pb._join(record_b, "tab-b2")
        self.assertEqual([v["user_id"] for v in viewers], [self.user_a.id, self.user_b.id])
        viewers = Pb._get_viewers("res.partner", self.partner.id)
        b_entry = next(v for v in viewers if v["user_id"] == self.user_b.id)
        self.assertEqual(b_entry["tab_count"], 2, "tabs of a same user are merged")
        self.assertTrue(b_entry["is_editing"])

        # rejoin of the same tab is an upsert, not a duplicate
        Pa._join(record_a, "tab-a")
        self.assertEqual(
            self.env["record.presence"].search_count([("user_id", "=", self.user_a.id)]), 1
        )

        # user A cannot remove B's rows, even with B's tab id
        Pa._leave("tab-b1", [("res.partner", self.partner.id)])
        self.assertEqual(
            self.env["record.presence"].search_count([("user_id", "=", self.user_b.id)]), 2
        )
        Pb._leave("tab-b1", [("res.partner", self.partner.id)])
        Pb._leave("tab-b2", [("res.partner", self.partner.id)])
        viewers = Pa._get_viewers("res.partner", self.partner.id)
        self.assertEqual([v["user_id"] for v in viewers], [self.user_a.id])

    def test_editing_flag(self):
        P = self._presence(self.user_a)
        record = P._get_target_record("res.partner", self.partner.id)
        P._join(record, "tab-a")
        self.env.cr.precommit.data.pop("bus.bus.values", None)
        P._set_editing(record, "tab-a", True)
        self.assertEqual(len(self._bus_values()), 1)
        self.assertTrue(P._get_viewers("res.partner", self.partner.id)[0]["is_editing"])
        # unchanged value: no notification
        P._set_editing(record, "tab-a", True)
        self.assertEqual(len(self._bus_values()), 1)

    def test_access(self):
        P = self._presence(self.user_a)
        self.assertFalse(P._get_target_record("res.users", self.user_b.id), "model not enabled")
        param = self.env["ir.config_parameter"].search([], limit=1)
        self.assertFalse(P._get_target_record("ir.config_parameter", param.id), "no read access")
        self.assertFalse(P._get_target_record("res.partner", 0))
        self.assertFalse(P._get_target_record("res.partner", self.partner.id + 10**6))

    def test_websocket_subscription(self):
        param = self.env["ir.config_parameter"].search([], limit=1)
        mock_wsrequest = MagicMock()
        mock_wsrequest.session.uid = self.user_a.id
        with patch("odoo.addons.bus.models.ir_websocket.wsrequest", new=mock_wsrequest):
            data = self.env["ir.websocket"].with_user(self.user_a)._prepare_subscribe_data([
                f"record_presence:res.partner:{self.partner.id}",
                f"record_presence:ir.config_parameter:{param.id}",
                "record_presence:res.partner:not_an_id",
            ], 0)
        # Channels come back normalised by ``channel_with_db``:
        # ``(dbname, channel)`` for strings, ``(dbname, model, id, subchannel)`` for records.
        channels = list(data["channels"])
        self.assertFalse([
            c for c in channels
            if len(c) == 2 and isinstance(c[1], str) and c[1].startswith("record_presence:")
        ])
        record_channels = [c for c in channels if len(c) == 4 and c[3] == "record_presence"]
        self.assertEqual(record_channels, [
            (self.env.cr.dbname, "res.partner", self.partner.id, "record_presence"),
        ])

    def test_heartbeat_and_gc(self):
        P = self._presence(self.user_a)
        record = P._get_target_record("res.partner", self.partner.id)
        P._join(record, "tab-a")
        row = self.env["record.presence"].search([("tab_id", "=", "tab-a")])
        row.last_seen = fields.Datetime.now() - timedelta(hours=1)
        self.assertFalse(P._get_viewers("res.partner", self.partner.id), "stale viewers are hidden")
        self.env["record.presence"]._gc_stale_presence()
        self.assertFalse(row.exists())
        # heartbeat re-creates the row and returns the state
        result = P._heartbeat("tab-a", [(record, False)])
        key = f"res.partner,{self.partner.id}"
        self.assertEqual([v["user_id"] for v in result[key]], [self.user_a.id])

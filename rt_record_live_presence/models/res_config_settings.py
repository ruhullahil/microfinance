from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    record_presence_heartbeat = fields.Integer(
        "Presence heartbeat (seconds)",
        config_parameter="record_presence.heartbeat_interval",
        default=60,
        help="How often each browser tab confirms it is still displaying its record. "
             "Lower = ghosts disappear faster, higher = less server load (min 15).",
    )
    record_presence_model_count = fields.Integer(compute="_compute_record_presence_model_count")

    def _compute_record_presence_model_count(self):
        count = self.env["record.presence.model"].search_count([])
        for settings in self:
            settings.record_presence_model_count = count

from odoo import api, fields, models


class RecordPresenceModel(models.Model):
    """Configuration: the list of models whose form view shows live presence."""

    _name = "record.presence.model"
    _description = "Live Presence - Enabled Model"
    _order = "sequence, id"
    # Any create / write / unlink drops the cached ``_get_presence_config``.
    _clear_cache_name = "default"

    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    model_id = fields.Many2one(
        "ir.model",
        string="Model",
        required=True,
        ondelete="cascade",
        domain=[("transient", "=", False)],
    )
    model = fields.Char("Technical Name", related="model_id.model", store=True, index=True, readonly=True)
    show_editing = fields.Boolean(
        "Show editing indicator",
        default=True,
        help="Flag the avatar of users having unsaved changes on the record.",
    )

    _model_unique = models.Constraint(
        "UNIQUE(model_id)",
        "Live presence is already configured for this model.",
    )

    @api.model
    @api.ormcache()
    def _get_presence_config(self):
        """Return ``{model_name: {"show_editing": bool}}``.

        Cached: called on every session_info, every join and every subscribe.
        """
        configs = self.sudo().search([])
        return {
            config.model: {
                "show_editing": config.show_editing,
            }
            for config in configs
            if config.model
        }

    @api.model
    def _is_enabled(self, model_name):
        return model_name in self._get_presence_config()

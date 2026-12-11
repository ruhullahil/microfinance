from odoo import models


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    def session_info(self):
        """Ship the presence configuration with the session so that the web
        client knows, without any extra request, on which models it must
        track presence. Nothing at all happens client side for other models."""
        result = super().session_info()
        user = self.env.user
        if user and user._is_internal():
            result["record_presence"] = {
                "models": self.env["record.presence.model"]._get_presence_config(),
                "heartbeat": self.env["record.presence"]._get_heartbeat_interval(),
            }
        return result

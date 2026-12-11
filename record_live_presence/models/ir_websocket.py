import re

from odoo import models

from .record_presence import BUS_SUBCHANNEL

# Channel string sent by the web client: "record_presence:<model>:<id>"
PRESENCE_CHANNEL_PREFIX = "record_presence:"
PRESENCE_CHANNEL_REGEX = re.compile(r"^record_presence:(?P<model>[a-z0-9_.]+):(?P<res_id>\d+)$")


class IrWebsocket(models.AbstractModel):
    _inherit = "ir.websocket"

    def _build_bus_channel_list(self, channels):
        """Replace the client's ``record_presence:<model>:<id>`` strings by the
        record-based channel ``(record, "record_presence")``, but only when the
        model is configured and the user can read the record. A user can thus
        never listen to the presence of a record they are not allowed to see."""
        presence_channels = [
            channel for channel in channels
            if isinstance(channel, str) and channel.startswith(PRESENCE_CHANNEL_PREFIX)
        ]
        if not presence_channels:
            return super()._build_bus_channel_list(channels)
        channels = [channel for channel in channels if channel not in presence_channels]
        user = self.env.user
        if user and user._is_internal():
            Presence = self.env["record.presence"]
            for channel in presence_channels:
                if not (match := PRESENCE_CHANNEL_REGEX.match(channel)):
                    continue
                record = Presence._get_target_record(match["model"], int(match["res_id"]))
                if record:
                    channels.append((record, BUS_SUBCHANNEL))
        return super()._build_bus_channel_list(channels)

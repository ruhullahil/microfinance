{
    "name": "Live Record Presence",
    "version": "20.0.1.0.0",
    "category": "Productivity",
    "summary": "See who else has the same record open, live. Stop two people working on the same ticket, order or task.",
    "description": """
Live Record Presence
====================
Shows, on the form view of configured models, the avatars of the other users
that currently have the same record open (and whether they have unsaved
changes), updated in real time through Odoo's websocket bus.

* Only models listed in *Settings > Technical > Live Presence Models* are tracked.
* Zero request is made for models that are not configured.
* One request when a record is opened, one when it is closed, one light
  heartbeat per browser tab (default 60s); everything else is pushed.
""",
    "author": "Ruhullahil",
    "license": "LGPL-3",
    "price": 5.00,
    "currency": "USD",
    "depends": ["web", "bus", "base_setup"],
    "data": [
        "security/ir.access.csv",
        "data/ir_config_parameter.xml",
        "data/ir_cron.xml",
        "views/record_presence_model_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "rt_record_live_presence/static/src/**/*",
        ],
    },
    "images": ["static/description/banner.png"],
    "installable": True,
    "application": False,
}

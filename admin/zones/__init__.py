"""The admin center's zones, one module each (docs/admin/ADMIN-CENTER.md).

Each module defines `register(app)`. Every route needs a signed-in admin;
the dangerous ones need a fresh code too (auth.confirm_required).
"""


def register(app):
    from admin.zones import access, content, devices, mail, people, pulse, safety, system
    for zone in (system, people, access, mail, pulse, content, safety, devices):
        zone.register(app)

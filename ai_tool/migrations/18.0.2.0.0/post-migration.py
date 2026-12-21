# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    # The menu moved out of base.menu_custom, which a data update does not reset.
    env = api.Environment(cr, SUPERUSER_ID, {})
    env.ref("ai_tool.ai_menu_root").parent_id = False

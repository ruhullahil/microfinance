from odoo import models


class IrModuleModule(models.Model):
    _inherit = 'ir.module.module'

    def _register_hook(self):
        super()._register_hook()
        # The accounting chart of a fresh database is loaded in account's _register_hook, i.e.
        # after our post_init_hook; set the module accounts/journals up once it is in place.
        companies = self.env['res.company'].sudo().search([('mc_cash_journal_id', '=', False)])
        if companies and self.env['account.account'].sudo().search_count([], limit=1):
            companies._mc_setup_accounting()

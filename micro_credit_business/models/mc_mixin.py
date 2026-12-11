from odoo import api, fields, models


class McOrgMixin(models.AbstractModel):
    """Stored organisational stamp (company / collector / territory / region).

    Set once at creation from the assignment valid on the document date and
    never recomputed, so history stays with the person responsible at the time.
    """
    _name = 'mc.org.mixin'
    _description = 'Micro Credit Organisation Mixin'

    company_id = fields.Many2one(
        'res.company', required=True, index=True,
        default=lambda self: self.env.company)
    collector_id = fields.Many2one('res.users', string='Collector', index=True, copy=False)
    territory_id = fields.Many2one('mc.territory', string='Territory', index=True, copy=False)
    region_id = fields.Many2one('mc.region', string='Region', index=True, copy=False)
    posted_by_id = fields.Many2one('res.users', string='Posted By', copy=False, readonly=True)

    def _mc_post_move(self, move_vals):
        """Create and post the journal entry of this document with sudo.

        Collectors are not accountants, so the accounting write is done as sudo,
        but only after checking that the user may write this very document
        (access group + record rules). The posting user is stored on the document.
        """
        self.ensure_one()
        self.check_access('write')
        # sudo: explicit access check done above on the mc document
        move = self.env['account.move'].sudo().create(move_vals)
        move._post(soft=False)
        self.sudo().posted_by_id = self.env.user
        return move

    @api.model
    def _mc_org_vals(self, territory, date):
        """Collector / territory / region valid on ``date`` for ``territory``."""
        if not territory:
            return {'collector_id': False, 'territory_id': False, 'region_id': False}
        date = fields.Date.to_date(date) or fields.Date.context_today(self)
        collector = territory._collector_on(date)
        return {
            'collector_id': collector.id if collector else False,
            'territory_id': territory.id,
            'region_id': territory.region_id.id,
        }

    def _mc_analytic_distribution(self):
        self.ensure_one()
        distribution = {}
        for account in (self.region_id.analytic_account_id, self.territory_id.analytic_account_id):
            if account:
                distribution[str(account.id)] = 100
        return distribution or False

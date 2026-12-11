from odoo import api, fields, models


class McDueLine(models.Model):
    _name = 'mc.due.line'
    _description = 'Micro Credit Due Line (Need To Collect)'
    _inherit = ['mc.org.mixin']
    _order = 'due_date desc, sequence, id'
    _check_company_auto = True

    contract_id = fields.Many2one('mc.contract', required=True, index=True, ondelete='cascade',
                                  check_company=True)
    account_id = fields.Many2one('mc.account', required=True, index=True, check_company=True)
    partner_id = fields.Many2one(related='account_id.partner_id', store=True)
    type = fields.Selection([
        ('loan', 'Loan'),
        ('dps', 'DPS'),
        ('dps_and_loan', 'Loan and DPS'),
    ], required=True)
    due_date = fields.Date(required=True, index=True)
    generate_date = fields.Date(default=fields.Date.context_today)
    sequence = fields.Integer(default=10)
    currency_id = fields.Many2one(related='company_id.currency_id')

    exp_installment = fields.Monetary()
    exp_savings = fields.Monetary()
    exp_dps = fields.Monetary()
    exp_total = fields.Monetary(compute='_compute_exp_total', store=True)
    paid_installment = fields.Monetary(readonly=True, copy=False)
    paid_savings = fields.Monetary(readonly=True, copy=False)
    paid_dps = fields.Monetary(readonly=True, copy=False)
    paid_total = fields.Monetary(compute='_compute_paid_total', store=True)

    state = fields.Selection([
        ('not_mature', 'Upcoming'),
        ('mature', 'Due Today'),
        ('partial', 'Partially Paid'),
        ('paid', 'Paid'),
        ('marge', 'Missed'),
    ], default='not_mature', required=True, index=True)

    receipt_ids = fields.Many2many('mc.receipt', 'mc_receipt_due_line_rel', 'due_line_id', 'receipt_id',
                                   string='Receipts')
    sheet_line_ids = fields.One2many('mc.collection.line', 'due_line_id')
    sheet_line_id = fields.Many2one('mc.collection.line', string='Current Sheet Line', compute='_compute_sheet_line_id')

    _contract_date_uniq = models.Constraint(
        'UNIQUE(contract_id, due_date)', 'A contract can have only one due line per date.')
    _company_date_idx = models.Index('(company_id, due_date, collector_id, state)')

    @api.depends('exp_installment', 'exp_savings', 'exp_dps')
    def _compute_exp_total(self):
        for rec in self:
            rec.exp_total = rec.exp_installment + rec.exp_savings + rec.exp_dps

    @api.depends('paid_installment', 'paid_savings', 'paid_dps')
    def _compute_paid_total(self):
        for rec in self:
            rec.paid_total = rec.paid_installment + rec.paid_savings + rec.paid_dps

    @api.depends('sheet_line_ids')
    def _compute_sheet_line_id(self):
        for rec in self:
            rec.sheet_line_id = rec.sheet_line_ids[:1]

    def _refresh_paid(self):
        """Recompute paid amounts and status from posted receipts (post and cancel)."""
        today = fields.Date.context_today(self)
        for rec in self:
            posted = rec.receipt_ids.filtered(lambda r: r.state == 'posted')
            paid_i, paid_s, paid_d = (sum(posted.mapped(f)) for f in ('installment', 'savings', 'dps'))
            total = paid_i + paid_s + paid_d
            if total > 0:
                state = 'paid' if total >= rec.exp_total else 'partial'
            elif rec.due_date > today:
                state = 'not_mature'
            elif rec.due_date == today:
                state = 'mature'
            else:
                state = 'marge'
            rec.write({'paid_installment': paid_i, 'paid_savings': paid_s, 'paid_dps': paid_d,
                       'state': state})

    def unlink(self):
        # entered sheet lines of a deleted due line go with it (draft sheets only, see planning cleanup)
        self.sheet_line_ids.unlink()
        return super().unlink()

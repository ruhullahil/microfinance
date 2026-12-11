from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class McCashHandover(models.Model):
    _name = 'mc.cash.handover'
    _description = 'Cash Handover'
    _inherit = ['mc.org.mixin', 'mail.thread']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(copy=False, readonly=True, default='/')
    date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    journal_id = fields.Many2one(
        'account.journal', string='From Cash Journal', compute='_compute_journal', store=True,
        readonly=False, required=True, check_company=True, domain="[('type', 'in', ('cash', 'bank', 'general'))]")
    dest_journal_id = fields.Many2one(
        'account.journal', string='To (Office / Bank)', required=True, check_company=True,
        domain="[('type', 'in', ('cash', 'bank'))]", tracking=True)
    expected_amount = fields.Monetary(compute='_compute_expected', store=True, readonly=False)
    counted_amount = fields.Monetary(tracking=True)
    difference = fields.Monetary(compute='_compute_difference', store=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('posted', 'Posted'), ('cancel', 'Cancelled')],
        default='draft', required=True, copy=False, tracking=True)
    move_id = fields.Many2one('account.move', copy=False, readonly=True)
    note = fields.Text()

    @api.depends('territory_id', 'company_id')
    def _compute_journal(self):
        for rec in self:
            if rec.state == 'draft' and rec.company_id:
                rec.journal_id = rec.company_id._mc_cash_journal(rec.territory_id)

    def _journal_balance(self):
        self.ensure_one()
        account = self.journal_id.default_account_id
        if not account:
            return 0.0
        data = self.env['account.move.line']._read_group(
            [('journal_id', '=', self.journal_id.id), ('account_id', '=', account.id),
             ('parent_state', '=', 'posted'), ('date', '<=', self.date)],
            [], ['balance:sum'])
        return data[0][0] or 0.0

    @api.depends('journal_id', 'date')
    def _compute_expected(self):
        for rec in self:
            if rec.state == 'draft' and rec.journal_id:
                rec.expected_amount = rec._journal_balance()

    @api.depends('expected_amount', 'counted_amount')
    def _compute_difference(self):
        for rec in self:
            rec.difference = rec.counted_amount - rec.expected_amount

    @api.constrains('counted_amount')
    def _check_counted(self):
        for rec in self:
            if rec.counted_amount <= 0:
                raise ValidationError(_("The counted amount must be positive."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('mc.cash.handover') or '/'
            territory = self.env['mc.territory'].browse(vals.get('territory_id'))
            if territory:
                vals.setdefault('company_id', territory.company_id.id)
                date = fields.Date.to_date(vals.get('date')) or fields.Date.context_today(self)
                for key, val in self._mc_org_vals(territory, date).items():
                    vals.setdefault(key, val)
            if not vals.get('journal_id'):
                company = self.env['res.company'].browse(vals.get('company_id') or self.env.company.id)
                journal = company._mc_cash_journal(territory)
                if journal:
                    vals['journal_id'] = journal.id
            if not territory and 'collector_id' not in vals:
                vals['collector_id'] = self.env.uid
        return super().create(vals_list)

    def _prepare_move(self):
        self.ensure_one()
        company = self.company_id
        src = self.journal_id.default_account_id
        dst = self.dest_journal_id.default_account_id
        if not (src and dst):
            raise UserError(_("Both journals need a default account."))
        if self.journal_id == self.dest_journal_id:
            raise UserError(_("The source and destination journals must differ."))
        distribution = self._mc_analytic_distribution()
        base = {'name': self.name, 'analytic_distribution': distribution}
        lines = [
            (0, 0, dict(base, account_id=dst.id, debit=self.counted_amount, credit=0.0)),
            (0, 0, dict(base, account_id=src.id, debit=0.0, credit=self.expected_amount)),
        ]
        diff = self.currency_id.round(self.counted_amount - self.expected_amount)
        if diff:
            if not company.mc_cash_difference_account_id:
                raise UserError(_("Configure the Cash Difference account in the settings."))
            # shortage (counted < expected): debit the difference account; excess: credit it
            lines.append((0, 0, dict(
                base, account_id=company.mc_cash_difference_account_id.id,
                debit=-diff if diff < 0 else 0.0, credit=diff if diff > 0 else 0.0)))
        return {
            'move_type': 'entry', 'journal_id': self.journal_id.id, 'company_id': company.id,
            'date': self.date, 'ref': self.name, 'mc_category': 'handover',
            'mc_territory_id': self.territory_id.id, 'mc_collector_id': self.collector_id.id,
            'line_ids': lines,
        }

    def action_post(self):
        for rec in self.filtered(lambda r: r.state == 'draft'):
            rec.expected_amount = rec._journal_balance()
            move = rec._mc_post_move(rec._prepare_move())
            rec.write({'move_id': move.id, 'state': 'posted'})

    def action_cancel(self):
        for rec in self.filtered(lambda r: r.state == 'posted'):
            rec.move_id._reverse_moves([{'date': fields.Date.context_today(rec), 'ref': _("Reversal of %s", rec.name)}], cancel=True)
            rec.state = 'cancel'

    def action_draft(self):
        self.filtered(lambda r: r.state == 'cancel').write({'state': 'draft', 'move_id': False})

    def unlink(self):
        if any(rec.state == 'posted' for rec in self):
            raise UserError(_("A posted handover can't be deleted; cancel it first."))
        return super().unlink()

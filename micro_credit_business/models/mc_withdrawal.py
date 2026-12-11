from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class McWithdrawal(models.Model):
    _name = 'mc.withdrawal'
    _description = 'Savings / DPS Withdrawal'
    _inherit = ['mc.org.mixin', 'mail.thread']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(copy=False, readonly=True, default='/')
    account_id = fields.Many2one(
        'mc.account', required=True, index=True, check_company=True, tracking=True)
    partner_id = fields.Many2one(related='account_id.partner_id', store=True, index=True)
    type = fields.Selection(
        [('savings', 'Savings'), ('dps', 'DPS')], required=True, default='savings', tracking=True)
    contract_id = fields.Many2one(
        'mc.contract', string='DPS Contract', check_company=True,
        domain="[('account_id', '=', account_id), ('type', 'in', ('dps', 'dps_and_loan'))]")
    date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    amount = fields.Monetary(required=True, tracking=True)
    available = fields.Monetary(compute='_compute_available', store=True, readonly=True)
    remaining = fields.Monetary(compute='_compute_remaining', store=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('posted', 'Posted'), ('cancel', 'Cancelled')],
        default='draft', required=True, copy=False, tracking=True)
    move_id = fields.Many2one('account.move', copy=False, readonly=True)
    note = fields.Text()

    @api.depends('account_id', 'type')
    def _compute_available(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            acc = rec.account_id
            rec.available = (acc.savings_balance if rec.type == 'savings' else acc.dps_balance) if acc else 0.0

    @api.depends('available', 'amount')
    def _compute_remaining(self):
        for rec in self:
            rec.remaining = rec.available - rec.amount

    @api.constrains('amount')
    def _check_amount(self):
        for rec in self:
            if rec.amount <= 0:
                raise ValidationError(_("The withdrawal amount must be positive."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('mc.withdrawal') or '/'
            account = self.env['mc.account'].browse(vals.get('account_id'))
            if account:
                vals.setdefault('company_id', account.company_id.id)
                date = fields.Date.to_date(vals.get('date')) or fields.Date.context_today(self)
                org = self._mc_org_vals(account.territory_id, date)
                for key, val in org.items():
                    vals.setdefault(key, val)
        return super().create(vals_list)

    def _prepare_move(self):
        self.ensure_one()
        company = self.company_id
        journal = company._mc_cash_journal(self.territory_id)
        if not journal.default_account_id:
            raise UserError(_("Cash journal %s has no default account.", journal.display_name))
        ledger = company.mc_savings_account_id if self.type == 'savings' else company.mc_dps_account_id
        if not ledger:
            raise UserError(_("Configure the member savings/DPS accounts in the settings."))
        distribution = self._mc_analytic_distribution()
        common = {
            'partner_id': self.partner_id.id,
            'mc_account_id': self.account_id.id,
            'mc_contract_id': self.contract_id.id,
        }
        return {
            'move_type': 'entry',
            'journal_id': journal.id,
            'company_id': company.id,
            'date': self.date,
            'ref': self.name,
            'mc_account_id': self.account_id.id,
            'mc_contract_id': self.contract_id.id,
            'mc_territory_id': self.territory_id.id,
            'mc_collector_id': self.collector_id.id,
            'mc_category': 'withdraw_savings' if self.type == 'savings' else 'withdraw_dps',
            'line_ids': [
                (0, 0, dict(common, name=self.name, account_id=ledger.id, debit=self.amount,
                            credit=0.0, analytic_distribution=distribution)),
                (0, 0, dict(common, name=self.name, account_id=journal.default_account_id.id,
                            debit=0.0, credit=self.amount, analytic_distribution=distribution)),
            ],
        }

    def action_post(self):
        for rec in self.filtered(lambda r: r.state == 'draft'):
            acc = rec.account_id
            if rec.company_id.mc_block_withdraw_open_loan and acc.current_loan_id:
                raise UserError(_("Withdrawal is blocked while the member has an open loan."))
            # Live ledger balance, enforced at posting time (drop any cached balance first).
            acc.invalidate_recordset(['savings_balance', 'dps_balance'])
            live = acc.savings_balance if rec.type == 'savings' else acc.dps_balance
            if rec.currency_id.compare_amounts(rec.amount, live) > 0:
                raise UserError(_(
                    "You can't withdraw %(amount)s: only %(avail)s is available.",
                    amount=rec.amount, avail=live))
            rec.available = live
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
            raise UserError(_("A posted withdrawal can't be deleted; cancel it first."))
        return super().unlink()

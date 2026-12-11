from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import SQL

from ..lib import calculations
from .mc_contract import DPS_TYPES


class McReceipt(models.Model):
    _name = 'mc.receipt'
    _description = 'Micro Credit Receipt'
    _inherit = ['mc.org.mixin', 'mail.thread']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(default='New', copy=False, readonly=True, index=True)
    contract_id = fields.Many2one('mc.contract', index=True, check_company=True, tracking=True)
    account_id = fields.Many2one('mc.account', required=True, index=True, check_company=True,
                                 domain="[('active', '=', True)]")
    partner_id = fields.Many2one(related='account_id.partner_id', store=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date = fields.Date(required=True, default=fields.Date.context_today, index=True, tracking=True)
    installment = fields.Monetary(tracking=True)
    savings = fields.Monetary(tracking=True)
    dps = fields.Monetary(tracking=True)
    penalty = fields.Monetary()
    total = fields.Monetary(compute='_compute_total', store=True)
    applied_installment = fields.Monetary(readonly=True, copy=False)
    excess_to_savings = fields.Monetary(readonly=True, copy=False)
    interest_recognised = fields.Monetary(readonly=True, copy=False)
    due_line_ids = fields.Many2many('mc.due.line', 'mc_receipt_due_line_rel', 'receipt_id', 'due_line_id',
                                    string='Due Lines', copy=False)
    sheet_line_id = fields.Many2one('mc.collection.line', copy=False, index='btree_not_null',
                                    ondelete='set null')
    sheet_id = fields.Many2one(related='sheet_line_id.sheet_id', store=True)
    move_id = fields.Many2one('account.move', copy=False, readonly=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('posted', 'Posted'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, copy=False, tracking=True, index=True)
    origin = fields.Selection([
        ('sheet', 'Collection Sheet'),
        ('manual', 'Manual'),
        ('initial', 'Initial Deposit'),
        ('close_adjust', 'Close Adjustment (from savings)'),
        ('recovery', 'Recovery after Write-off'),
    ], default='manual', required=True)
    remarks = fields.Char()

    @api.depends('installment', 'savings', 'dps', 'penalty')
    def _compute_total(self):
        for rec in self:
            rec.total = rec.installment + rec.savings + rec.dps + rec.penalty

    @api.constrains('installment', 'savings', 'dps', 'penalty', 'contract_id', 'account_id')
    def _check_values(self):
        for rec in self:
            if min(rec.installment, rec.savings, rec.dps, rec.penalty) < 0:
                raise ValidationError(_('Amounts cannot be negative.'))
            if rec.contract_id and rec.contract_id.account_id != rec.account_id:
                raise ValidationError(_('The contract does not belong to this account.'))
            if rec.installment > 0 and not rec.contract_id:
                raise ValidationError(_('An installment needs a contract.'))
            if rec.dps > 0 and (not rec.contract_id or rec.contract_id.type not in DPS_TYPES):
                raise ValidationError(_('A DPS amount needs a DPS contract.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('mc.receipt') or 'New'
            if not vals.get('territory_id') and vals.get('account_id'):
                account = self.env['mc.account'].browse(vals['account_id'])
                vals.update({k: v for k, v in self._mc_org_vals(
                    account.territory_id, vals.get('date')).items() if k not in vals or not vals[k]})
        return super().create(vals_list)

    def unlink(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('Only draft receipts can be deleted; cancel posted ones instead.'))
        return super().unlink()

    # ------------------------------------------------------------------
    # posting
    # ------------------------------------------------------------------
    def _lock_contract(self):
        """Serialise concurrent receipts on one contract (remaining amount is read next)."""
        contract = self.contract_id
        if not contract:
            return
        self.env.cr.execute(SQL('SELECT id FROM mc_contract WHERE id = %s FOR UPDATE', contract.id))
        # another transaction may have posted meanwhile: drop stale cached residuals
        contract.invalidate_recordset()
        contract.receivable_line_id.invalidate_recordset(['amount_residual', 'amount_residual_currency',
                                                          'reconciled'])

    def _mc_category(self):
        self.ensure_one()
        if self.origin == 'close_adjust':
            return 'close'
        if self.origin == 'recovery':
            return 'writeoff'
        if self.installment > 0:
            return 'installment'
        if self.dps > 0:
            return 'dps'
        return 'savings'

    def _prepare_move_vals(self, applied, excess, recognised):
        """B-E02 / E03 / E09 / E10 / E11 (see Step 2, Part B)."""
        self.ensure_one()
        company = self.company_id
        currency = self.currency_id
        distribution = self._mc_analytic_distribution()
        partner = self.partner_id
        contract = self.contract_id
        recovery = self.origin == 'recovery'
        close_adjust = self.origin == 'close_adjust'

        if close_adjust:
            journal = company.mc_operations_journal_id
            source_account = company.mc_savings_account_id
            source_partner = partner
        else:
            journal = company._mc_cash_journal(self.territory_id)
            source_account = journal.default_account_id
            source_partner = self.env['res.partner']
        if not source_account:
            raise UserError(_('Journal %s has no default account.', journal.display_name))

        def line(account, debit=0.0, credit=0.0, name=None, member=True):
            return Command.create({
                'name': name or self.name,
                'account_id': account.id,
                'debit': currency.round(debit),
                'credit': currency.round(credit),
                'partner_id': partner.id if member else False,
                'mc_account_id': self.account_id.id if member else False,
                'mc_contract_id': contract.id if member and contract else False,
                'analytic_distribution': distribution,
            })

        lines = [Command.create({
            'name': self.name,
            'account_id': source_account.id,
            'debit': currency.round(self.total),
            'credit': 0.0,
            'partner_id': source_partner.id,
            'mc_account_id': self.account_id.id if close_adjust else False,
            'mc_contract_id': contract.id if close_adjust and contract else False,
            'analytic_distribution': distribution,
        })]
        if applied:
            lines.append(line(company.mc_receivable_account_id, credit=applied,
                              name=_('Installment %s', self.name)))
        if recovery and self.installment:
            lines.append(line(company.mc_recovery_income_account_id, credit=self.installment,
                              name=_('Recovery %s', self.name), member=False))
        if self.savings or excess:
            lines.append(line(company.mc_savings_account_id, credit=self.savings + excess,
                              name=_('Savings %s', self.name)))
        if self.dps:
            lines.append(line(company.mc_dps_account_id, credit=self.dps, name=_('DPS %s', self.name)))
        if recognised:
            lines.append(line(company.mc_unearned_account_id, debit=recognised,
                              name=_('Interest earned %s', self.name)))
            lines.append(line(company.mc_interest_income_account_id, credit=recognised,
                              name=_('Interest income %s', self.name), member=False))
        if self.penalty:
            lines.append(line(company.mc_penalty_income_account_id, credit=self.penalty,
                              name=_('Penalty %s', self.name), member=False))
        return {
            'move_type': 'entry',
            'date': self.date,
            'journal_id': journal.id,
            'company_id': company.id,
            'ref': self.name,
            'partner_id': partner.id,
            'mc_contract_id': contract.id,
            'mc_account_id': self.account_id.id,
            'mc_receipt_id': self.id,
            'mc_sheet_id': self.sheet_id.id,
            'mc_collector_id': self.collector_id.id,
            'mc_territory_id': self.territory_id.id,
            'mc_category': self._mc_category(),
            'line_ids': lines,
        }

    def _link_due_lines(self):
        for rec in self.filtered(lambda r: r.contract_id and not r.due_line_ids):
            due = self.env['mc.due.line'].search([
                ('contract_id', '=', rec.contract_id.id), ('due_date', '=', rec.date)], limit=1)
            if due:
                rec.due_line_ids = [Command.link(due.id)]

    def _check_duplicate(self):
        self.ensure_one()
        if self.origin != 'manual' or not self.contract_id or self.env.context.get('mc_allow_duplicate'):
            return
        other = self.search_count([
            ('id', '!=', self.id), ('state', '=', 'posted'), ('contract_id', '=', self.contract_id.id),
            ('date', '=', self.date), ('collector_id', '=', self.collector_id.id),
            ('origin', 'in', ('sheet', 'manual'))])
        if other:
            raise UserError(_(
                'A receipt for this contract, date and collector is already posted. '
                'Post again with the "mc_allow_duplicate" context to confirm.'))

    def action_post(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            if not rec.total:
                raise UserError(_('Nothing to post on receipt %s.', rec.name))
            if not rec.account_id.active:
                raise UserError(_('The account %s is archived.', rec.account_id.display_name))
            rec._check_duplicate()
            rec._post_one()
        return True

    def _post_one(self):
        self.ensure_one()
        contract = self.contract_id
        currency = self.currency_id
        recovery = self.origin == 'recovery'
        applied = excess = recognised = 0.0
        self._lock_contract()
        if contract and self.installment > 0 and not recovery:
            remaining = contract.remaining_amount if contract.receivable_line_id else 0.0
            applied, excess = calculations.apply_installment(self.installment, remaining)
            applied = currency.round(applied)
            excess = currency.round(self.installment - applied)
            if applied:
                applied_before = max(0.0, contract.total_payable - remaining)
                recognised = currency.round(calculations.interest_recognition(
                    applied_before, applied, contract.principal,
                    contract.total_payable - contract.principal))
        move = self._mc_post_move(self._prepare_move_vals(applied, excess, recognised))
        if applied:
            loan_line = move.line_ids.filtered(
                lambda l: l.account_id == self.company_id.mc_receivable_account_id)
            (loan_line + contract.receivable_line_id).reconcile()
        self._link_due_lines()
        self.write({
            'state': 'posted',
            'move_id': move.id,
            'applied_installment': applied,
            'excess_to_savings': excess,
            'interest_recognised': recognised,
        })
        self.due_line_ids._refresh_paid()

    def action_cancel(self):
        for rec in self:
            if rec.state == 'draft':
                rec.state = 'cancel'
            elif rec.state == 'posted':
                rec._lock_contract()
                rec.move_id.sudo()._mc_reverse()
                rec.state = 'cancel'
                rec.due_line_ids._refresh_paid()
        return True

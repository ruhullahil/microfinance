from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..lib import calculations

LOAN_TYPES = ('loan', 'dps_and_loan')
DPS_TYPES = ('dps', 'dps_and_loan')


class McContract(models.Model):
    _name = 'mc.contract'
    _description = 'Micro Credit Loan / DPS Contract'
    _inherit = ['mc.org.mixin', 'mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Contract No', default='New', copy=False, readonly=True, index=True)
    account_id = fields.Many2one(
        'mc.account', required=True, index=True, tracking=True, check_company=True,
        domain="[('active', '=', True)]")
    partner_id = fields.Many2one(related='account_id.partner_id', store=True, index=True)
    type = fields.Selection([
        ('loan', 'Loan'),
        ('dps', 'DPS'),
        ('dps_and_loan', 'Loan and DPS'),
    ], required=True, default='loan', tracking=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('running', 'Running'),
        ('closed', 'Closed'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, copy=False, tracking=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id', store=True)

    # Pricing
    duration_type_id = fields.Many2one('mc.duration.type', required=True)
    collection_type_id = fields.Many2one('mc.collection.type', required=True)
    interest_rate = fields.Float(digits=(16, 4))
    penalty_rate = fields.Float(digits=(16, 4))
    savings_interest_rate = fields.Float(digits=(16, 4))
    installment_count = fields.Integer()
    principal = fields.Monetary(tracking=True)
    total_payable = fields.Monetary(compute='_compute_amounts', store=True)
    installment_amount = fields.Monetary(compute='_compute_amounts', store=True)
    actual_installment_amount = fields.Monetary(string='Actual Installment per Visit')
    dps_amount = fields.Monetary(string='DPS per Visit')
    savings_amount = fields.Monetary(string='Savings per Visit', compute='_compute_amounts', store=True)

    # Schedule
    date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    collection_interval = fields.Integer(default=7)
    first_collection_date = fields.Date()
    next_collection_date = fields.Date(index=True, copy=False)
    remaining_installment_count = fields.Integer(copy=False)

    # Initial
    initial_savings_amount = fields.Monetary()
    initial_dps_amount = fields.Monetary()

    # Accounting
    disbursement_move_id = fields.Many2one('account.move', copy=False, readonly=True)
    receivable_line_id = fields.Many2one('account.move.line', copy=False, readonly=True, index='btree_not_null')
    close_move_id = fields.Many2one('account.move', copy=False, readonly=True)
    close_option = fields.Selection([
        ('paid', 'Close - fully paid'),
        ('waive', 'Close - waive remaining interest'),
        ('writeoff', 'Close - write off'),
        ('savings_then_waive_or_writeoff', 'Close - adjust from savings, then waive / write off the rest'),
        ('leave_open', 'Close - leave balance open'),
    ], copy=False, readonly=True)
    close_reason = fields.Text(copy=False, readonly=True)
    close_date = fields.Date(copy=False, readonly=True)

    receipt_ids = fields.One2many('mc.receipt', 'contract_id')
    due_line_ids = fields.One2many('mc.due.line', 'contract_id')

    # Live amounts (from the ledger and posted receipts, never stored)
    applied_total = fields.Monetary(compute='_compute_live')
    remaining_amount = fields.Monetary(compute='_compute_live', string='Remaining (with interest)')
    principal_recovered = fields.Monetary(compute='_compute_live')
    principal_remaining = fields.Monetary(compute='_compute_live')
    interest_recognised = fields.Monetary(compute='_compute_live')
    interest_unearned = fields.Monetary(compute='_compute_live')
    excess_to_savings_total = fields.Monetary(compute='_compute_live')

    _check_installment_count = models.Constraint(
        'CHECK(installment_count >= 0)', 'Installment count cannot be negative.')

    # ------------------------------------------------------------------
    # computes / onchanges
    # ------------------------------------------------------------------
    @api.depends('type', 'principal', 'interest_rate', 'installment_count',
                 'actual_installment_amount', 'dps_amount')
    def _compute_amounts(self):
        for rec in self:
            total = installment = 0.0
            if rec.type in LOAN_TYPES and rec.principal:
                total = rec.currency_id.round(calculations.total_payable(rec.principal, rec.interest_rate))
                installment = calculations.installment_floor(total, rec.installment_count)
            rec.total_payable = total
            rec.installment_amount = installment
            rec.savings_amount = calculations.savings_per_visit(
                rec.actual_installment_amount, installment, rec.dps_amount) \
                if rec.actual_installment_amount else 0.0

    @api.depends('state', 'type', 'principal', 'total_payable',
                 'receivable_line_id.amount_residual',
                 'receipt_ids.state', 'receipt_ids.applied_installment',
                 'receipt_ids.interest_recognised', 'receipt_ids.excess_to_savings')
    def _compute_live(self):
        for rec in self:
            posted = rec.receipt_ids.filtered(lambda r: r.state == 'posted')
            applied = sum(posted.mapped('applied_installment'))
            recognised = sum(posted.mapped('interest_recognised'))
            remaining = 0.0
            if rec.state in ('running', 'closed') and rec.receivable_line_id:
                remaining = rec.receivable_line_id.amount_residual
            rec.applied_total = applied
            rec.remaining_amount = remaining
            rec.principal_recovered = min(rec.principal, applied)
            rec.interest_recognised = recognised
            rec.excess_to_savings_total = sum(posted.mapped('excess_to_savings'))
            if remaining > 0:
                rec.principal_remaining = max(0.0, rec.principal - applied)
                rec.interest_unearned = max(0.0, (rec.total_payable - rec.principal) - recognised)
            else:
                rec.principal_remaining = 0.0
                rec.interest_unearned = 0.0

    @api.onchange('duration_type_id', 'collection_type_id')
    def _onchange_pricing(self):
        if self.collection_type_id:
            self.collection_interval = self.collection_type_id.duration_in_days
        if not (self.duration_type_id and self.collection_type_id):
            return
        pricing = self.env['mc.pricing'].search([
            ('company_id', '=', self.company_id.id),
            ('duration_type_id', '=', self.duration_type_id.id),
            ('collection_type_id', '=', self.collection_type_id.id),
        ], limit=1)
        if pricing:
            self.interest_rate = pricing.interest_rate
            self.penalty_rate = pricing.penalty_rate
            self.savings_interest_rate = pricing.savings_interest_rate
            self.installment_count = pricing.installment_count
            self.remaining_installment_count = pricing.installment_count
            if pricing.default_actual_installment and not self.actual_installment_amount:
                self.actual_installment_amount = pricing.default_actual_installment

    @api.onchange('installment_count')
    def _onchange_installment_count(self):
        self.remaining_installment_count = self.installment_count

    @api.onchange('first_collection_date')
    def _onchange_first_collection_date(self):
        self.next_collection_date = self.first_collection_date

    # ------------------------------------------------------------------
    # constraints
    # ------------------------------------------------------------------
    @api.constrains('actual_installment_amount', 'installment_amount', 'dps_amount', 'savings_amount')
    def _check_actual_installment(self):
        for rec in self:
            if rec.actual_installment_amount and rec.actual_installment_amount < rec.installment_amount:
                raise ValidationError(_('The actual installment per visit cannot be lower than the installment.'))
            if rec.actual_installment_amount and rec.savings_amount < 0:
                raise ValidationError(_('Installment plus DPS exceed the actual amount per visit.'))

    @api.constrains('type', 'principal', 'installment_count', 'state')
    def _check_loan_values(self):
        for rec in self.filtered(lambda r: r.state != 'cancel'):
            if rec.type in LOAN_TYPES:
                if rec.principal <= 0:
                    raise ValidationError(_('The principal must be greater than zero for a loan.'))
                if rec.installment_count <= 0:
                    raise ValidationError(_('The installment count must be greater than zero.'))

    @api.constrains('state', 'type', 'account_id')
    def _check_one_open_contract(self):
        for rec in self.filtered(lambda r: r.state == 'running'):
            others = self.search([
                ('account_id', '=', rec.account_id.id),
                ('state', '=', 'running'),
                ('id', '!=', rec.id),
            ])
            for other in others:
                if (rec.type in LOAN_TYPES and other.type in LOAN_TYPES) or \
                        (rec.type in DPS_TYPES and other.type in DPS_TYPES):
                    raise ValidationError(_(
                        'Account %(account)s already has an open contract of the same kind (%(other)s).',
                        account=rec.account_id.display_name, other=other.name))

    # ------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('mc.contract') or 'New'
            account = self.env['mc.account'].browse(vals.get('account_id'))
            if account and not vals.get('territory_id'):
                vals.update(self._mc_org_vals(account.territory_id, vals.get('date')))
            if not vals.get('remaining_installment_count') and vals.get('installment_count'):
                vals['remaining_installment_count'] = vals['installment_count']
            if not vals.get('next_collection_date') and vals.get('first_collection_date'):
                vals['next_collection_date'] = vals['first_collection_date']
            if not vals.get('collection_interval') and vals.get('collection_type_id'):
                vals['collection_interval'] = self.env['mc.collection.type'].browse(
                    vals['collection_type_id']).duration_in_days
        return super().create(vals_list)

    def unlink(self):
        if any(rec.state != 'draft' or rec.disbursement_move_id for rec in self):
            raise UserError(_('Only never-confirmed draft contracts can be deleted.'))
        return super().unlink()

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    def _check_confirmable(self):
        self.ensure_one()
        if not self.account_id.active:
            raise UserError(_('The account is archived.'))
        if self.type in LOAN_TYPES and (self.principal <= 0 or self.installment_count <= 0):
            raise UserError(_('Set the principal and the installment count first.'))
        if not self.first_collection_date:
            raise UserError(_('Set the first collection date.'))
        if not self.collection_interval or self.collection_interval < 1:
            raise UserError(_('The collection interval must be at least one day.'))
        self._check_one_open_contract_before_confirm()

    def _check_one_open_contract_before_confirm(self):
        self.ensure_one()
        others = self.search([('account_id', '=', self.account_id.id), ('state', '=', 'running'),
                              ('id', '!=', self.id)])
        for other in others:
            if (self.type in LOAN_TYPES and other.type in LOAN_TYPES) or \
                    (self.type in DPS_TYPES and other.type in DPS_TYPES):
                raise UserError(_('Account %(account)s already has an open contract of the same kind (%(other)s).',
                                  account=self.account_id.display_name, other=other.name))

    def _prepare_disbursement_move(self):
        self.ensure_one()
        company = self.company_id
        journal = company._mc_cash_journal(self.territory_id)
        if not journal.default_account_id:
            raise UserError(_('The cash journal %s has no default account.', journal.display_name))
        distribution = self._mc_analytic_distribution()
        partner = self.partner_id
        interest = self.currency_id.round(self.total_payable - self.principal)
        common = {
            'partner_id': partner.id,
            'mc_account_id': self.account_id.id,
            'mc_contract_id': self.id,
            'analytic_distribution': distribution,
        }
        lines = [
            Command.create({**common, 'name': _('Loan %s', self.name),
                            'account_id': company.mc_receivable_account_id.id,
                            'debit': self.total_payable, 'credit': 0.0}),
            Command.create({**common, 'partner_id': False, 'name': _('Cash disbursed %s', self.name),
                            'account_id': journal.default_account_id.id,
                            'debit': 0.0, 'credit': self.principal}),
        ]
        if interest:
            lines.append(Command.create({
                **common, 'name': _('Unearned interest %s', self.name),
                'account_id': company.mc_unearned_account_id.id,
                'debit': 0.0, 'credit': interest}))
        return {
            'move_type': 'entry',
            'date': self.date,
            'journal_id': journal.id,
            'company_id': company.id,
            'ref': self.name,
            'partner_id': partner.id,
            'mc_contract_id': self.id,
            'mc_account_id': self.account_id.id,
            'mc_collector_id': self.collector_id.id,
            'mc_territory_id': self.territory_id.id,
            'mc_category': 'disbursement',
            'line_ids': lines,
        }

    def action_confirm(self):
        for rec in self:
            if rec.state != 'draft':
                continue
            rec._check_confirmable()
            vals = rec._mc_org_vals(rec.account_id.territory_id, rec.date)
            vals.update(
                next_collection_date=rec.first_collection_date,
                remaining_installment_count=rec.installment_count,
            )
            rec.write(vals)
            if rec.type in LOAN_TYPES:
                move = rec._mc_post_move(rec._prepare_disbursement_move())
                receivable = move.line_ids.filtered(
                    lambda l: l.account_id == rec.company_id.mc_receivable_account_id)
                rec.write({'disbursement_move_id': move.id, 'receivable_line_id': receivable.id})
            rec.state = 'running'
            if rec.initial_savings_amount > 0 or rec.initial_dps_amount > 0:
                receipt = self.env['mc.receipt'].create({
                    'contract_id': rec.id,
                    'account_id': rec.account_id.id,
                    'date': rec.date,
                    'savings': rec.initial_savings_amount,
                    'dps': rec.initial_dps_amount,
                    'origin': 'initial',
                    **rec._mc_org_vals(rec.account_id.territory_id, rec.date),
                })
                receipt.action_post()
        return True

    def action_reset_to_draft(self):
        for rec in self:
            if rec.state != 'running':
                raise UserError(_('Only a running contract can be reset to draft.'))
            posted = rec.receipt_ids.filtered(lambda r: r.state == 'posted')
            if posted.filtered(lambda r: r.origin != 'initial'):
                raise UserError(_('This contract already has collections; reset is not possible.'))
            posted.action_cancel()
            if rec.disbursement_move_id:
                rec.disbursement_move_id.sudo()._mc_reverse()
            # un-collected schedule of the cancelled contract is removed
            rec.due_line_ids.sudo().unlink()
            rec.write({
                'state': 'draft',
                'disbursement_move_id': False,
                'receivable_line_id': False,
                'next_collection_date': rec.first_collection_date,
                'remaining_installment_count': rec.installment_count,
            })
        return True

    def action_cancel(self):
        if any(rec.state != 'draft' for rec in self):
            raise UserError(_('Only draft contracts can be cancelled.'))
        self.state = 'cancel'

    def action_open_close_wizard(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('micro_credit_business.action_mc_contract_close')
        action['context'] = {'default_contract_id': self.id, 'active_id': self.id, 'active_model': 'mc.contract'}
        return action

    # ------------------------------------------------------------------
    # planning
    # ------------------------------------------------------------------
    def _planning_values(self, due_date):
        """Values of the due line for ``due_date`` (BR-09)."""
        self.ensure_one()
        installment = 0.0
        if self.type in LOAN_TYPES and self.remaining_amount > 0:
            installment = self.installment_amount
        vals = {
            'contract_id': self.id,
            'account_id': self.account_id.id,
            'company_id': self.company_id.id,
            'type': self.type,
            'due_date': due_date,
            'generate_date': fields.Date.context_today(self),
            'sequence': self.account_id.collection_sequence,
            'exp_installment': installment,
            'exp_savings': max(self.savings_amount, 0.0),
            'exp_dps': self.dps_amount,
            'state': 'not_mature',
        }
        vals.update(self._mc_org_vals(self.account_id.territory_id, due_date))
        return vals

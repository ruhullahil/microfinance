from odoo import _, api, fields, models
from odoo.exceptions import UserError


class McAccount(models.Model):
    _name = 'mc.account'
    _description = "Member Account (Passbook)"
    _inherit = ['mail.thread']
    _order = 'territory_id, collection_sequence, name, id'
    _check_company_auto = True
    _rec_names_search = ['name', 'partner_id.name', 'partner_id.mc_code', 'partner_id.nid_no', 'partner_id.mobile']

    name = fields.Char(
        string="Member No", required=True, copy=False, tracking=True,
        default=lambda self: self.env['ir.sequence'].next_by_code('mc.account'))
    partner_id = fields.Many2one(
        'res.partner', string="Member", required=True, index=True, tracking=True,
        domain="[('is_mc_member', '=', True)]")
    account_type_id = fields.Many2one('mc.account.type', string="Account Type", required=True, ondelete='restrict')
    book_no = fields.Char(string="Book No")
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    active = fields.Boolean(default=True, tracking=True)
    remarks = fields.Text()
    description = fields.Text()
    risk_factor = fields.Float(string="Risk Factor")
    collection_sequence = fields.Integer(
        string="Sheet Order", index=True, help="Position of the member on collection sheets of the territory.")
    territory_id = fields.Many2one(
        'mc.territory', related='partner_id.mc_territory_id', store=True, index=True, string="Territory")
    manager_id = fields.Many2one(
        'res.users', related='territory_id.manager_id', string="Account Manager")

    savings_balance = fields.Monetary(compute='_compute_balances', currency_field='currency_id')
    dps_balance = fields.Monetary(string="DPS Balance", compute='_compute_balances', currency_field='currency_id')
    current_loan_id = fields.Many2one('mc.contract', string="Current Loan", compute='_compute_current_contracts')
    current_dps_id = fields.Many2one('mc.contract', string="Current DPS", compute='_compute_current_contracts')
    loan_given_total = fields.Monetary(compute='_compute_totals', currency_field='currency_id')
    installments_received_total = fields.Monetary(compute='_compute_totals', currency_field='currency_id')
    last_collection_date = fields.Date(compute='_compute_last_collection')
    last_collection_user_id = fields.Many2one('res.users', compute='_compute_last_collection')

    contract_ids = fields.One2many('mc.contract', 'account_id', string="Loans / DPS")

    _name_company_uniq = models.Constraint(
        'unique(company_id, name)', "The member number must be unique per company.")

    # ---------------------------------------------------------------- computes
    @api.depends('company_id')
    def _compute_balances(self):
        self.savings_balance = 0.0
        self.dps_balance = 0.0
        records = self.filtered('id')
        if not records:
            return
        for fname, company_field in (('savings_balance', 'mc_savings_account_id'), ('dps_balance', 'mc_dps_account_id')):
            gl_accounts = records.company_id[company_field]
            if not gl_accounts:
                continue
            # sudo: balances are display-only; access was already checked on mc.account
            groups = self.env['account.move.line'].sudo()._read_group(
                [('mc_account_id', 'in', records.ids), ('account_id', 'in', gl_accounts.ids),
                 ('parent_state', '=', 'posted')],
                groupby=['mc_account_id', 'account_id'], aggregates=['balance:sum'])
            totals = {}
            for account, gl_account, balance in groups:
                if gl_account == account.company_id[company_field]:
                    totals[account.id] = totals.get(account.id, 0.0) - balance
            for rec in records:
                rec[fname] = totals.get(rec.id, 0.0)

    @api.depends('contract_ids.state', 'contract_ids.type')
    def _compute_current_contracts(self):
        self.current_loan_id = False
        self.current_dps_id = False
        records = self.filtered('id')
        if not records:
            return
        contracts = self.env['mc.contract'].search(
            [('account_id', 'in', records.ids), ('state', '=', 'running')], order='id desc')
        for rec in records:
            mine = contracts.filtered(lambda c: c.account_id == rec)
            rec.current_loan_id = mine.filtered(lambda c: c.type in ('loan', 'dps_and_loan'))[:1]
            rec.current_dps_id = mine.filtered(lambda c: c.type in ('dps', 'dps_and_loan'))[:1]

    def _compute_totals(self):
        self.loan_given_total = 0.0
        self.installments_received_total = 0.0
        records = self.filtered('id')
        if not records:
            return
        given = {account.id: total for account, total in self.env['mc.contract']._read_group(
            [('account_id', 'in', records.ids), ('type', 'in', ('loan', 'dps_and_loan')),
             ('state', 'in', ('running', 'closed'))],
            groupby=['account_id'], aggregates=['principal:sum'])}
        receivable = records.company_id.mc_receivable_account_id
        received = {}
        if receivable:
            # sudo: display-only totals; access already checked on mc.account
            for account, balance in self.env['account.move.line'].sudo()._read_group(
                    [('mc_account_id', 'in', records.ids), ('account_id', 'in', receivable.ids),
                     ('parent_state', '=', 'posted'), ('move_id.mc_category', '=', 'installment')],
                    groupby=['mc_account_id'], aggregates=['balance:sum']):
                received[account.id] = -balance
        for rec in records:
            rec.loan_given_total = given.get(rec.id, 0.0)
            rec.installments_received_total = received.get(rec.id, 0.0)

    def _compute_last_collection(self):
        self.last_collection_date = False
        self.last_collection_user_id = False
        Receipt = self.env['mc.receipt']
        for rec in self.filtered('id'):
            receipt = Receipt.search(
                [('account_id', '=', rec.id), ('state', '=', 'posted'), ('origin', '=', 'sheet')],
                order='date desc, id desc', limit=1)
            rec.last_collection_date = receipt.date
            rec.last_collection_user_id = receipt.collector_id

    # ------------------------------------------------------------ create/write
    @api.model_create_multi
    def create(self, vals_list):
        partner_model = self.env['res.partner']
        for vals in vals_list:
            if not vals.get('collection_sequence') and vals.get('partner_id'):
                territory = partner_model.browse(vals['partner_id']).mc_territory_id
                last = self.with_context(active_test=False).search(
                    [('territory_id', '=', territory.id)], order='collection_sequence desc', limit=1)
                vals['collection_sequence'] = (last.collection_sequence or 0) + 10
        return super().create(vals_list)

    def write(self, vals):
        if 'active' in vals and not vals['active']:
            for rec in self.filtered('active'):
                if rec.current_loan_id or rec.current_dps_id:
                    raise UserError(_(
                        "Account %(name)s has a running contract and cannot be archived.", name=rec.name))
                rounding = rec.currency_id.rounding
                if abs(rec.savings_balance) >= rounding or abs(rec.dps_balance) >= rounding:
                    raise UserError(_(
                        "Account %(name)s has a savings/DPS balance and cannot be archived.", name=rec.name))
        return super().write(vals)

    @api.depends('name', 'partner_id.name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s - %s" % (rec.name or "", rec.partner_id.name or "") if rec.partner_id else rec.name

    # ----------------------------------------------------------------- actions
    def action_open_ledger(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Journal Items"),
            'res_model': 'account.move.line',
            'view_mode': 'list,form',
            'domain': [('mc_account_id', '=', self.id), ('parent_state', '=', 'posted')],
        }

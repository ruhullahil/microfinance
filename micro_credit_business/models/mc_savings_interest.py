from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class McSavingsInterestRun(models.Model):
    _name = 'mc.savings.interest.run'
    _description = 'Savings Interest Run'
    _inherit = ['mail.thread']
    _order = 'date_to desc, id desc'
    _check_company_auto = True

    name = fields.Char(required=True, copy=False, default=lambda self: _('New'))
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(required=True, tracking=True)
    date_to = fields.Date(required=True, tracking=True)
    territory_id = fields.Many2one('mc.territory', check_company=True)
    method = fields.Selection(
        [('adb', 'Average Daily Balance')], default='adb', required=True)
    state = fields.Selection(
        [('draft', 'Draft'), ('computed', 'Computed'), ('posted', 'Posted'), ('reversed', 'Reversed')],
        default='draft', required=True, copy=False, tracking=True)
    line_ids = fields.One2many('mc.savings.interest.line', 'run_id', copy=False)
    total_interest = fields.Monetary(compute='_compute_total', store=True)
    move_id = fields.Many2one('account.move', copy=False, readonly=True)

    @api.depends('line_ids.interest')
    def _compute_total(self):
        for run in self:
            run.total_interest = sum(run.line_ids.mapped('interest'))

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for run in self:
            if run.date_from > run.date_to:
                raise UserError(_("The period start must not be after its end."))

    def action_compute(self):
        Line = self.env['mc.savings.interest.line']
        for run in self:
            if run.state not in ('draft', 'computed'):
                raise UserError(_("Only draft runs can be computed."))
            run.line_ids.unlink()
            company = run.company_id
            if not company.mc_savings_account_id:
                raise UserError(_("Configure the Member Savings account in the settings."))
            domain = [('company_id', '=', company.id)]
            if run.territory_id:
                domain.append(('territory_id', '=', run.territory_id.id))
            accounts = self.env['mc.account'].search(domain)
            days = (run.date_to - run.date_from).days + 1
            balances = run._adb_by_account(accounts, days)
            vals_list = []
            for account in accounts:
                total = balances.get(account.id, 0.0)
                if total <= 0:
                    continue
                contract = account.current_loan_id or account.current_dps_id
                rate = contract.savings_interest_rate if contract else 0.0
                avg = total / days
                interest = company.currency_id.round(avg * rate / 100.0 * days / 365.0)
                if not interest:
                    continue
                vals_list.append({
                    'run_id': run.id, 'account_id': account.id, 'balance': company.currency_id.round(avg),
                    'rate': rate, 'days': days, 'interest': interest,
                })
            Line.create(vals_list)
            run.state = 'computed'

    def _adb_by_account(self, accounts, days):
        """Return {account_id: sum of daily balances over the period}."""
        self.ensure_one()
        ledger = self.company_id.mc_savings_account_id
        base = [
            ('account_id', '=', ledger.id), ('parent_state', '=', 'posted'),
            ('mc_account_id', 'in', accounts.ids), ('company_id', '=', self.company_id.id),
        ]
        opening = defaultdict(float)
        for acc, bal in self.env['account.move.line']._read_group(
                base + [('date', '<', self.date_from)], ['mc_account_id'], ['balance:sum']):
            opening[acc.id] = -bal
        result = defaultdict(float)
        for acc_id, bal in opening.items():
            result[acc_id] += bal * days
        for acc, date, bal in self.env['account.move.line']._read_group(
                base + [('date', '>=', self.date_from), ('date', '<=', self.date_to)],
                ['mc_account_id', 'date:day'], ['balance:sum']):
            # a movement counts from its date until the end of the period (inclusive)
            remaining_days = (self.date_to - fields.Date.to_date(date)).days + 1
            result[acc.id] += -bal * remaining_days
        return result

    def _distribution(self, territory):
        dist = {}
        for analytic in (territory.region_id.analytic_account_id, territory.analytic_account_id):
            if analytic:
                dist[str(analytic.id)] = 100
        return dist

    def action_post(self):
        for run in self:
            if run.state != 'computed':
                raise UserError(_("Compute the run before posting it."))
            if not run.line_ids:
                raise UserError(_("There is no interest to post."))
            company = run.company_id
            journal = company.mc_operations_journal_id
            if not (journal and company.mc_savings_interest_expense_account_id):
                raise UserError(_("Configure the operations journal and the savings interest expense account."))
            lines = []
            for line in run.line_ids:
                acc = line.account_id
                dist = run._distribution(acc.territory_id)
                common = {
                    'name': _("Savings interest %s", acc.name), 'partner_id': acc.partner_id.id,
                    'mc_account_id': acc.id, 'analytic_distribution': dist,
                }
                lines.append((0, 0, dict(common, account_id=company.mc_savings_interest_expense_account_id.id,
                                         debit=line.interest, credit=0.0)))
                lines.append((0, 0, dict(common, account_id=company.mc_savings_account_id.id,
                                         debit=0.0, credit=line.interest)))
            move = self.env['account.move'].create({
                'move_type': 'entry', 'journal_id': journal.id, 'company_id': company.id,
                'date': run.date_to, 'ref': run.name, 'mc_category': 'savings_interest',
                'mc_territory_id': run.territory_id.id, 'line_ids': lines,
            })
            move.action_post()
            run.write({'move_id': move.id, 'state': 'posted'})

    def action_reverse(self):
        for run in self.filtered(lambda r: r.state == 'posted'):
            run.move_id._reverse_moves(
                [{'date': fields.Date.context_today(run), 'ref': _("Reversal of %s", run.name)}], cancel=True)
            run.state = 'reversed'

    def action_draft(self):
        self.filtered(lambda r: r.state == 'computed').write({'state': 'draft'})

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == _('New'):
                vals['name'] = _("Savings Interest %(from)s - %(to)s", **{
                    'from': vals.get('date_from'), 'to': vals.get('date_to')})
        return super().create(vals_list)

    def unlink(self):
        if any(run.state in ('posted', 'reversed') for run in self):
            raise UserError(_("Posted runs can't be deleted."))
        return super().unlink()


class McSavingsInterestLine(models.Model):
    _name = 'mc.savings.interest.line'
    _description = 'Savings Interest Line'
    _order = 'account_id'

    run_id = fields.Many2one('mc.savings.interest.run', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='run_id.company_id', store=True)
    currency_id = fields.Many2one(related='run_id.currency_id')
    account_id = fields.Many2one('mc.account', required=True)
    partner_id = fields.Many2one(related='account_id.partner_id')
    balance = fields.Monetary(string='Average Balance')
    rate = fields.Float(string='Annual Rate (%)', digits=(16, 4))
    days = fields.Integer()
    interest = fields.Monetary()

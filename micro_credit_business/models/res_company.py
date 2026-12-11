from odoo import Command, _, fields, models

# field -> (code, name, odoo account type, reconcile)
MC_ACCOUNT_FIELDS = {
    'mc_receivable_account_id': ('1301', 'Loan Receivable - Members', 'asset_receivable', True),
    'mc_unearned_account_id': ('2301', 'Unearned Interest on Loans', 'liability_current', False),
    'mc_savings_account_id': ('2311', 'Member Savings (Deposit)', 'liability_current', True),
    'mc_dps_account_id': ('2312', 'Member DPS', 'liability_current', True),
    'mc_interest_income_account_id': ('4101', 'Loan Interest Income (Service Charge)', 'income', False),
    'mc_penalty_income_account_id': ('4102', 'Penalty Income', 'income', False),
    'mc_recovery_income_account_id': ('4103', 'Bad Debt Recovery', 'income_other', False),
    'mc_savings_interest_expense_account_id': ('5101', 'Savings Interest Expense', 'expense', False),
    'mc_loan_loss_account_id': ('5102', 'Loan Loss (Write-off)', 'expense', False),
    'mc_cash_difference_account_id': ('1019', 'Cash Difference', 'expense', False),
}
# accounts created but not mapped to a company field (used by entry types / cash journal)
MC_EXTRA_ACCOUNTS = [
    ('4109', 'Other Income', 'income', False),
    ('5201', 'Fuel Cost', 'expense', False),
    ('5202', 'Salary Cost', 'expense', False),
    ('5209', 'Other Cost', 'expense', False),
    ('1011', 'Micro Credit Cash', 'asset_cash', False),
]

# (name, entry type, account code, flag)
MC_ENTRY_TYPES = [
    ("Fuel", 'expense', '5201', 'is_fuel_cost'),
    ("Salary", 'expense', '5202', 'is_salary_cost'),
    ("Other Cost", 'expense', '5209', 'is_other_cost'),
    ("Other Income", 'income', '4109', 'is_other_income'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    mc_receivable_account_id = fields.Many2one('account.account', string="Loan Receivable", check_company=True)
    mc_unearned_account_id = fields.Many2one('account.account', string="Unearned Interest", check_company=True)
    mc_savings_account_id = fields.Many2one('account.account', string="Member Savings", check_company=True)
    mc_dps_account_id = fields.Many2one('account.account', string="Member DPS", check_company=True)
    mc_interest_income_account_id = fields.Many2one('account.account', string="Loan Interest Income", check_company=True)
    mc_penalty_income_account_id = fields.Many2one('account.account', string="Penalty Income", check_company=True)
    mc_recovery_income_account_id = fields.Many2one('account.account', string="Bad Debt Recovery", check_company=True)
    mc_savings_interest_expense_account_id = fields.Many2one(
        'account.account', string="Savings Interest Expense", check_company=True)
    mc_loan_loss_account_id = fields.Many2one('account.account', string="Loan Loss (Write-off)", check_company=True)
    mc_cash_difference_account_id = fields.Many2one('account.account', string="Cash Difference", check_company=True)
    mc_cash_journal_id = fields.Many2one(
        'account.journal', string="MC Cash Journal", check_company=True, domain="[('type', '=', 'cash')]")
    mc_operations_journal_id = fields.Many2one(
        'account.journal', string="MC Operations Journal", check_company=True, domain="[('type', '=', 'general')]")
    mc_cash_journal_mode = fields.Selection(
        [('company', "One cash journal for the company"), ('territory', "One cash journal per territory")],
        string="Cash Journal Mode", default='territory', required=True)
    mc_lookahead_days = fields.Integer(string="Planning Look-ahead (days)", default=2)
    mc_block_withdraw_open_loan = fields.Boolean(string="Block Withdrawal With Open Loan", default=False)
    mc_nominee_required = fields.Boolean(string="Nominee Required", default=True)
    mc_region_plan_id = fields.Many2one('account.analytic.plan', string="Region Analytic Plan")
    mc_territory_plan_id = fields.Many2one('account.analytic.plan', string="Territory Analytic Plan")

    def _mc_cash_journal(self, territory=None):
        """Cash journal to use for a territory (territory mode) or the company one."""
        self.ensure_one()
        if self.mc_cash_journal_mode == 'territory' and territory and territory.cash_journal_id:
            return territory.cash_journal_id
        return self.mc_cash_journal_id

    def _mc_ensure_plans(self):
        """Create the Region / Territory analytic plans when missing."""
        Plan = self.env['account.analytic.plan'].sudo()  # configuration data, created for any user
        for company in self.sudo():
            for fname, name in (('mc_region_plan_id', "Region"), ('mc_territory_plan_id', "Territory")):
                if not company[fname]:
                    plan = Plan.search([('name', '=', name), ('parent_id', '=', False)], limit=1)
                    company[fname] = plan or Plan.create({'name': name})

    def _mc_setup_accounting(self):
        """Create (if missing) the accounts, journals and analytic plans of the module
        and map them on the company. Safe to run several times."""
        Account = self.env['account.account'].sudo()
        Journal = self.env['account.journal'].sudo()
        for company in self.sudo():
            acc_env = Account.with_company(company)

            def get_account(code, name, acc_type, reconcile, acc_env=acc_env, company=company):
                account = acc_env.search([('code', '=', code), ('company_ids', 'in', company.id)], limit=1)
                if not account:
                    account = acc_env.create({
                        'code': code,
                        'name': name,
                        'account_type': acc_type,
                        'reconcile': reconcile,
                        'company_ids': [Command.set([company.id])],
                    })
                return account

            vals = {}
            for fname, spec in MC_ACCOUNT_FIELDS.items():
                account = get_account(*spec)
                if not company[fname]:
                    vals[fname] = account.id
            for spec in MC_EXTRA_ACCOUNTS:
                get_account(*spec)
            # default entry types (idempotent)
            EntryType = self.env['mc.entry.type'].sudo()
            for name, etype, code, flag in MC_ENTRY_TYPES:
                if not EntryType.with_context(active_test=False).search_count(
                        [('company_id', '=', company.id), (flag, '=', True)]):
                    account = acc_env.search([('code', '=', code), ('company_ids', 'in', company.id)], limit=1)
                    EntryType.create({'name': name, 'type': etype, 'account_id': account.id,
                                      'company_id': company.id, flag: True})
            cash_account = get_account('1011', 'Micro Credit Cash', 'asset_cash', False)

            journal_env = Journal.with_company(company)
            if not company.mc_cash_journal_id:
                journal = journal_env.search(
                    [('code', '=', 'MCC'), ('company_id', '=', company.id)], limit=1)
                if not journal:
                    journal = journal_env.create({
                        'name': _("MC Cash"), 'code': 'MCC', 'type': 'cash',
                        'company_id': company.id, 'default_account_id': cash_account.id,
                    })
                vals['mc_cash_journal_id'] = journal.id
            if not company.mc_operations_journal_id:
                journal = journal_env.search(
                    [('code', '=', 'MCO'), ('company_id', '=', company.id)], limit=1)
                if not journal:
                    journal = journal_env.create({
                        'name': _("MC Operations"), 'code': 'MCO', 'type': 'general',
                        'company_id': company.id,
                    })
                vals['mc_operations_journal_id'] = journal.id
            if vals:
                company.write(vals)
            company._mc_ensure_plans()
        return True

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    mc_receivable_account_id = fields.Many2one(related='company_id.mc_receivable_account_id', readonly=False)
    mc_unearned_account_id = fields.Many2one(related='company_id.mc_unearned_account_id', readonly=False)
    mc_savings_account_id = fields.Many2one(related='company_id.mc_savings_account_id', readonly=False)
    mc_dps_account_id = fields.Many2one(related='company_id.mc_dps_account_id', readonly=False)
    mc_interest_income_account_id = fields.Many2one(related='company_id.mc_interest_income_account_id', readonly=False)
    mc_penalty_income_account_id = fields.Many2one(related='company_id.mc_penalty_income_account_id', readonly=False)
    mc_recovery_income_account_id = fields.Many2one(related='company_id.mc_recovery_income_account_id', readonly=False)
    mc_savings_interest_expense_account_id = fields.Many2one(
        related='company_id.mc_savings_interest_expense_account_id', readonly=False)
    mc_loan_loss_account_id = fields.Many2one(related='company_id.mc_loan_loss_account_id', readonly=False)
    mc_cash_difference_account_id = fields.Many2one(related='company_id.mc_cash_difference_account_id', readonly=False)
    mc_cash_journal_id = fields.Many2one(related='company_id.mc_cash_journal_id', readonly=False)
    mc_operations_journal_id = fields.Many2one(related='company_id.mc_operations_journal_id', readonly=False)
    mc_cash_journal_mode = fields.Selection(related='company_id.mc_cash_journal_mode', readonly=False)
    mc_lookahead_days = fields.Integer(related='company_id.mc_lookahead_days', readonly=False)
    mc_block_withdraw_open_loan = fields.Boolean(related='company_id.mc_block_withdraw_open_loan', readonly=False)
    mc_nominee_required = fields.Boolean(related='company_id.mc_nominee_required', readonly=False)

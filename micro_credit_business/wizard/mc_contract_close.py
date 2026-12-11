from odoo import _, api, fields, models
from odoo.exceptions import UserError


class McContractClose(models.TransientModel):
    _name = 'mc.contract.close'
    _description = 'Close Contract Wizard'

    contract_id = fields.Many2one('mc.contract', required=True, readonly=True)
    company_id = fields.Many2one(related='contract_id.company_id')
    currency_id = fields.Many2one(related='contract_id.currency_id')
    date = fields.Date(required=True, default=fields.Date.context_today)
    remaining_amount = fields.Monetary(related='contract_id.remaining_amount')
    principal_remaining = fields.Monetary(related='contract_id.principal_remaining')
    interest_unearned = fields.Monetary(related='contract_id.interest_unearned')
    savings_balance = fields.Monetary(related='contract_id.account_id.savings_balance')
    option = fields.Selection([
        ('paid', 'Close - fully paid'),
        ('waive', 'Close - waive remaining interest'),
        ('writeoff', 'Close - write off'),
        ('savings_then_waive_or_writeoff', 'Close - adjust from savings, then waive / write off the rest'),
        ('leave_open', 'Close - leave balance open'),
    ], required=True, default='paid')
    reason = fields.Text()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'contract_id' in fields_list and not res.get('contract_id'):
            if self.env.context.get('active_model') == 'mc.contract' and self.env.context.get('active_id'):
                res['contract_id'] = self.env.context['active_id']
        return res

    def _is_zero(self, amount):
        return self.currency_id.is_zero(amount)

    def _prepare_close_move(self, journal, lines, category):
        contract = self.contract_id
        company = contract.company_id
        distribution = contract._mc_analytic_distribution() if hasattr(contract, '_mc_analytic_distribution') else {}
        vals_lines = []
        for account, debit, credit, extra in lines:
            vals = {
                'name': _("Close %s", contract.name), 'account_id': account.id,
                'debit': debit, 'credit': credit,
                'partner_id': contract.partner_id.id, 'mc_account_id': contract.account_id.id,
                'mc_contract_id': contract.id, 'analytic_distribution': distribution or False,
            }
            vals.update(extra)
            vals_lines.append((0, 0, vals))
        return {
            'move_type': 'entry', 'journal_id': journal.id, 'company_id': company.id,
            'date': self.date, 'ref': _("Close %s", contract.name), 'mc_category': category,
            'mc_contract_id': contract.id, 'mc_account_id': contract.account_id.id,
            'mc_territory_id': contract.territory_id.id, 'mc_collector_id': contract.collector_id.id,
            'line_ids': vals_lines,
        }

    def _post_close_move(self, kind):
        """kind: 'waive' (B-E08a) or 'writeoff' (B-E08b). Returns the posted move or None."""
        contract = self.contract_id
        company = contract.company_id
        remaining = contract.remaining_amount
        if self._is_zero(remaining):
            return self.env['account.move']
        unearned = min(contract.interest_unearned, remaining)
        journal = company.mc_operations_journal_id
        if not (journal and company.mc_receivable_account_id and company.mc_unearned_account_id):
            raise UserError(_("Configure the operations journal and loan accounts in the settings."))
        receivable = company.mc_receivable_account_id
        unearned_acc = company.mc_unearned_account_id
        if kind == 'waive':
            lines = [(unearned_acc, unearned, 0.0, {}), (receivable, 0.0, unearned, {})]
            category = 'close'
        else:
            principal_loss = remaining - unearned
            if not company.mc_loan_loss_account_id:
                raise UserError(_("Configure the Loan Loss account in the settings."))
            lines = [(unearned_acc, unearned, 0.0, {}),
                     (company.mc_loan_loss_account_id, principal_loss, 0.0, {}),
                     (receivable, 0.0, remaining, {})]
            category = 'writeoff'
        lines = [line for line in lines if not self._is_zero(line[1] + line[2])]
        move = self.env['account.move'].create(self._prepare_close_move(journal, lines, category))
        move.action_post()
        # reconcile the credit on Loan Receivable with the contract's receivable line
        credit_line = move.line_ids.filtered(
            lambda l: l.account_id == receivable and l.credit)
        (credit_line | contract.receivable_line_id).reconcile()
        return move

    def action_close(self):
        self.ensure_one()
        contract = self.contract_id
        if contract.state != 'running':
            raise UserError(_("Only running contracts can be closed."))
        option = self.option
        is_manager = self.env.user.has_group('micro_credit_business.group_mc_manager')
        if option != 'paid' and not (self.reason or '').strip():
            raise UserError(_("A reason is required for this closing option."))
        if option in ('leave_open',) and not is_manager:
            raise UserError(_("Only a manager can leave the balance open."))
        # lock the contract row to avoid concurrent closing/receipts
        self.env.cr.execute("SELECT id FROM mc_contract WHERE id = %s FOR UPDATE", (contract.id,))
        contract.invalidate_recordset()
        kind = None
        if option == 'paid':
            if not self._is_zero(contract.remaining_amount):
                raise UserError(_("The contract still has a remaining amount; choose another option."))
        elif option == 'waive':
            if not self._is_zero(contract.principal_remaining):
                raise UserError(_("The principal is not fully recovered; interest can't be waived."))
            kind = 'waive'
        elif option == 'writeoff':
            if not is_manager:
                raise UserError(_("Only a manager can write off a loan."))
            kind = 'writeoff'
        elif option == 'savings_then_waive_or_writeoff':
            contract.account_id.invalidate_recordset(['savings_balance', 'dps_balance'])
            savings = contract.account_id.savings_balance
            amount = min(savings, contract.remaining_amount)
            if amount > 0 and not self._is_zero(amount):
                receipt = self.env['mc.receipt'].create({
                    'contract_id': contract.id, 'account_id': contract.account_id.id,
                    'date': self.date, 'installment': amount, 'origin': 'close_adjust',
                })
                receipt.action_post()
                contract.invalidate_recordset()
            if not self._is_zero(contract.remaining_amount):
                if self._is_zero(contract.principal_remaining):
                    kind = 'waive'
                else:
                    if not is_manager:
                        raise UserError(_("Only a manager can write off the remaining principal."))
                    kind = 'writeoff'
        move = self._post_close_move(kind) if kind else self.env['account.move']
        contract.write({
            'state': 'closed', 'close_option': option, 'close_reason': self.reason,
            'close_date': self.date, 'close_move_id': move.id or False,
        })
        # remove future, untouched due lines of the closed contract
        self.env['mc.due.line'].search([
            ('contract_id', '=', contract.id), ('state', 'in', ('not_mature', 'mature')),
            ('receipt_ids', '=', False)]).unlink()
        if hasattr(contract, 'message_post'):
            contract.message_post(body=_("Contract closed (%(opt)s). Reason: %(reason)s",
                                         opt=dict(self._fields['option'].selection)[option],
                                         reason=self.reason or '-'))
        return {'type': 'ir.actions.act_window_close'}

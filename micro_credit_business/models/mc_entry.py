from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class McEntryType(models.Model):
    _name = 'mc.entry.type'
    _description = 'Income / Expense Entry Type'
    _order = 'sequence, id'

    name = fields.Char(required=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    type = fields.Selection([('income', 'Income'), ('expense', 'Expense')], required=True, default='expense')
    is_fuel_cost = fields.Boolean(string='Fuel')
    is_salary_cost = fields.Boolean(string='Salary')
    is_other_cost = fields.Boolean(string='Other Cost')
    is_other_income = fields.Boolean(string='Other Income')
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    account_id = fields.Many2one(
        'account.account', string='Account', required=True, check_company=True,
        help="Expense or income account used when entries of this type are posted.")

    _check_company_auto = True


class McEntry(models.Model):
    _name = 'mc.entry'
    _description = 'Income / Expense Entry'
    _inherit = ['mc.org.mixin', 'mail.thread']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(copy=False, readonly=True, default='/')
    entry_type_id = fields.Many2one(
        'mc.entry.type', string='Entry For', required=True, check_company=True, tracking=True)
    type = fields.Selection(related='entry_type_id.type', store=True)
    territory_id = fields.Many2one(required=True)
    date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    amount = fields.Monetary(required=True, tracking=True)
    remarks = fields.Text()
    state = fields.Selection(
        [('draft', 'Draft'), ('posted', 'Posted'), ('cancel', 'Cancelled')],
        default='draft', required=True, copy=False, tracking=True)
    move_id = fields.Many2one('account.move', copy=False, readonly=True)

    @api.constrains('amount')
    def _check_amount(self):
        for rec in self:
            if rec.amount <= 0:
                raise ValidationError(_("The amount must be positive."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals.get('name') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('mc.entry') or '/'
            territory = self.env['mc.territory'].browse(vals.get('territory_id'))
            if territory:
                vals.setdefault('company_id', territory.company_id.id)
                date = fields.Date.to_date(vals.get('date')) or fields.Date.context_today(self)
                for key, val in self._mc_org_vals(territory, date).items():
                    vals.setdefault(key, val)
        return super().create(vals_list)

    def _prepare_move(self):
        self.ensure_one()
        journal = self.company_id._mc_cash_journal(self.territory_id)
        cash = journal.default_account_id
        if not cash:
            raise UserError(_("Cash journal %s has no default account.", journal.display_name))
        distribution = self._mc_analytic_distribution()
        is_expense = self.type == 'expense'
        main = {
            'name': self.entry_type_id.name, 'account_id': self.entry_type_id.account_id.id,
            'debit': self.amount if is_expense else 0.0,
            'credit': 0.0 if is_expense else self.amount,
            'analytic_distribution': distribution,
        }
        cash_line = {
            'name': self.entry_type_id.name, 'account_id': cash.id,
            'debit': 0.0 if is_expense else self.amount,
            'credit': self.amount if is_expense else 0.0,
            'analytic_distribution': distribution,
        }
        return {
            'move_type': 'entry',
            'journal_id': journal.id,
            'company_id': self.company_id.id,
            'date': self.date,
            'ref': self.name,
            'mc_territory_id': self.territory_id.id,
            'mc_collector_id': self.collector_id.id,
            'mc_category': 'entry',
            'mc_entry_type_id': self.entry_type_id.id,
            'line_ids': [(0, 0, main), (0, 0, cash_line)],
        }

    def action_post(self):
        for rec in self.filtered(lambda r: r.state == 'draft'):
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
            raise UserError(_("A posted entry can't be deleted; cancel it first."))
        return super().unlink()

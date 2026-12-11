from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from ..lib import calculations
from ..lib.ordering import SHEET_ORDER


class McCollectionSheet(models.Model):
    _name = 'mc.collection.sheet'
    _description = 'Micro Credit Collection Sheet'
    _inherit = ['mc.org.mixin', 'mail.thread']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char(default='New', copy=False, readonly=True, index=True)
    date = fields.Date(required=True, default=fields.Date.context_today, index=True, tracking=True)
    type = fields.Selection([
        ('loan', 'Loan'),
        ('dps', 'DPS'),
        ('dps_and_loan', 'Loan and DPS'),
    ], required=True, default='loan')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('posted', 'Posted'),
        ('cancel', 'Cancelled'),
    ], default='draft', required=True, copy=False, tracking=True, index=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    line_ids = fields.One2many('mc.collection.line', 'sheet_id', copy=True)
    printed_at = fields.Datetime(copy=False, readonly=True)
    changed_after_print = fields.Boolean(copy=False, readonly=True)
    total_expected = fields.Monetary(compute='_compute_totals', store=True)
    total_collected = fields.Monetary(compute='_compute_totals', store=True)

    _sheet_uniq = models.Constraint(
        'UNIQUE(company_id, date, collector_id, territory_id, type)',
        'A collection sheet already exists for this date, collector, territory and type.')

    @api.depends('line_ids.exp_total', 'line_ids.total')
    def _compute_totals(self):
        for rec in self:
            rec.total_expected = sum(rec.line_ids.mapped('exp_total'))
            rec.total_collected = sum(rec.line_ids.mapped('total'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'New') == 'New':
                vals['name'] = self.env['ir.sequence'].next_by_code('mc.collection.sheet') or 'New'
            if vals.get('territory_id') and not vals.get('region_id'):
                vals['region_id'] = self.env['mc.territory'].browse(vals['territory_id']).region_id.id
        return super().create(vals_list)

    def write(self, vals):
        if 'printed_at' in vals and 'changed_after_print' not in vals:
            vals['changed_after_print'] = False
        return super().write(vals)

    def unlink(self):
        if any(rec.state == 'posted' for rec in self):
            raise UserError(_('A posted sheet cannot be deleted; reset it first.'))
        return super().unlink()

    def _mc_ordered_lines(self):
        """Lines in THE shared order (print = entry = SL)."""
        self.ensure_one()
        return self.env['mc.collection.line'].search([('sheet_id', '=', self.id)], order=SHEET_ORDER)

    def _mc_print(self, xmlid):
        self.ensure_one()
        self.printed_at = fields.Datetime.now()
        return self.env.ref(xmlid).report_action(self)

    def action_print_default(self):
        return self._mc_print('micro_credit_business.action_report_mc_collection_sheet_default')

    def action_print_karim_daily(self):
        return self._mc_print('micro_credit_business.action_report_mc_collection_sheet_karim_daily')

    def action_print_karim_weekly(self):
        return self._mc_print('micro_credit_business.action_report_mc_collection_sheet_karim_weekly')

    def action_print_daily_entry(self):
        return self._mc_print('micro_credit_business.action_report_mc_daily_entry')

    def action_fill_expected(self):
        for rec in self.filtered(lambda s: s.state == 'draft'):
            for line in rec.line_ids:
                line.write({'savings': line.exp_savings, 'installment': line.exp_installment,
                            'dps': line.exp_dps})
        return True

    def action_post(self):
        Receipt = self.env['mc.receipt']
        for sheet in self:
            if sheet.state != 'draft':
                raise UserError(_('Only a draft sheet can be posted.'))
            for line in sheet._mc_ordered_lines():
                if line.receipt_id or line.total <= 0:
                    continue
                receipt = Receipt.create(line._prepare_receipt_vals())
                receipt.action_post()
                line.receipt_id = receipt
            sheet.state = 'posted'
        return True

    def action_reset(self):
        if not self.env.user.has_group('micro_credit_business.group_mc_manager'):
            raise AccessError(_('Only a manager can reset a posted sheet.'))
        for sheet in self:
            if sheet.state != 'posted':
                raise UserError(_('Only a posted sheet can be reset.'))
            receipts = sheet.line_ids.receipt_id.filtered(lambda r: r.state == 'posted')
            receipts.action_cancel()
            sheet.line_ids.write({'receipt_id': False})
            sheet.state = 'draft'
        return True


class McCollectionLine(models.Model):
    _name = 'mc.collection.line'
    _description = 'Micro Credit Collection Sheet Line'
    _order = SHEET_ORDER
    _check_company_auto = True

    sheet_id = fields.Many2one('mc.collection.sheet', required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(related='sheet_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='sheet_id.company_id.currency_id')
    sl = fields.Integer(string='SL', compute='_compute_sl')
    sequence = fields.Integer(default=10)
    account_id = fields.Many2one('mc.account', required=True, index=True, check_company=True)
    contract_id = fields.Many2one('mc.contract', index=True, check_company=True)
    due_line_id = fields.Many2one('mc.due.line', index=True, ondelete='set null', check_company=True)

    member_no = fields.Char(related='account_id.name', store=True, index=True)
    member_name = fields.Char(related='account_id.partner_id.name')
    member_mobile = fields.Char(related='account_id.partner_id.mobile')
    member_father = fields.Char(related='account_id.partner_id.father_name')
    loan_date = fields.Date(related='contract_id.date')
    savings_balance = fields.Monetary(related='account_id.savings_balance')
    dps_balance = fields.Monetary(related='account_id.dps_balance')
    remaining_amount = fields.Monetary(related='contract_id.remaining_amount')

    exp_savings = fields.Monetary(compute='_compute_exp', store=True, readonly=False)
    exp_installment = fields.Monetary(compute='_compute_exp', store=True, readonly=False)
    exp_dps = fields.Monetary(compute='_compute_exp', store=True, readonly=False)
    exp_total = fields.Monetary(compute='_compute_exp_total', store=True)

    savings = fields.Monetary()
    installment = fields.Monetary()
    dps = fields.Monetary()
    total = fields.Monetary(compute='_compute_total', store=True)
    excess_to_savings = fields.Monetary(compute='_compute_excess')
    note = fields.Char(compute='_compute_excess')
    warning = fields.Char(compute='_compute_excess')
    receipt_id = fields.Many2one('mc.receipt', copy=False, readonly=True, ondelete='set null')

    @api.depends('sheet_id.line_ids.sequence', 'sheet_id.line_ids.member_no')
    def _compute_sl(self):
        by_sheet = {}
        for line in self:
            sheet = line.sheet_id
            if sheet.id and sheet.id not in by_sheet:
                by_sheet[sheet.id] = {
                    l.id: i for i, l in enumerate(sheet._mc_ordered_lines(), start=1)}
            line.sl = by_sheet.get(sheet.id, {}).get(line.id, 0)

    @api.depends('due_line_id')
    def _compute_exp(self):
        for line in self:
            due = line.due_line_id
            if due:
                line.exp_savings = due.exp_savings
                line.exp_installment = due.exp_installment
                line.exp_dps = due.exp_dps
            else:
                line.exp_savings = line.exp_savings or 0.0
                line.exp_installment = line.exp_installment or 0.0
                line.exp_dps = line.exp_dps or 0.0

    @api.depends('exp_savings', 'exp_installment', 'exp_dps')
    def _compute_exp_total(self):
        for line in self:
            line.exp_total = line.exp_savings + line.exp_installment + line.exp_dps

    @api.depends('savings', 'installment', 'dps')
    def _compute_total(self):
        for line in self:
            line.total = line.savings + line.installment + line.dps

    @api.depends('installment', 'savings', 'dps', 'contract_id.remaining_amount',
                 'exp_savings', 'exp_installment', 'exp_dps')
    def _compute_excess(self):
        for line in self:
            excess = 0.0
            if line.installment > 0:
                remaining = line.contract_id.remaining_amount if line.contract_id else 0.0
                excess = calculations.apply_installment(line.installment, remaining)[1]
            line.excess_to_savings = excess
            line.note = _('excess %s -> savings', excess) if excess else False
            unexpected = []
            if line.savings > 0 and not line.exp_savings:
                unexpected.append(_('savings'))
            if line.installment > 0 and not line.exp_installment:
                unexpected.append(_('installment'))
            if line.dps > 0 and not line.exp_dps:
                unexpected.append(_('DPS'))
            line.warning = _('Nothing was due for: %s', ', '.join(unexpected)) if unexpected else False

    @api.constrains('savings', 'installment', 'dps')
    def _check_amounts(self):
        for line in self:
            if line.savings < 0 or line.installment < 0 or line.dps < 0:
                raise UserError(_('Collected amounts cannot be negative.'))

    def _prepare_receipt_vals(self):
        self.ensure_one()
        sheet = self.sheet_id
        return {
            'contract_id': self.contract_id.id,
            'account_id': self.account_id.id,
            'date': sheet.date,
            'savings': self.savings,
            'installment': self.installment,
            'dps': self.dps,
            'origin': 'sheet',
            'sheet_line_id': self.id,
            'due_line_ids': [(6, 0, self.due_line_id.ids)],
            'company_id': sheet.company_id.id,
            'collector_id': sheet.collector_id.id,
            'territory_id': sheet.territory_id.id,
            'region_id': sheet.region_id.id,
        }

    # "changed after print": adding/removing lines or changing expectations (not typed amounts)
    _PRINT_FIELDS = ('sequence', 'account_id', 'contract_id', 'due_line_id',
                     'exp_savings', 'exp_installment', 'exp_dps')

    def _flag_changed_after_print(self):
        self.sheet_id.filtered(lambda s: s.printed_at and not s.changed_after_print) \
            .write({'changed_after_print': True})

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        lines._flag_changed_after_print()
        return lines

    def write(self, vals):
        res = super().write(vals)
        if any(f in vals for f in self._PRINT_FIELDS):
            self._flag_changed_after_print()
        return res

    def unlink(self):
        sheets = self.sheet_id
        res = super().unlink()
        sheets.exists().filtered(lambda s: s.printed_at and not s.changed_after_print) \
            .write({'changed_after_print': True})
        return res

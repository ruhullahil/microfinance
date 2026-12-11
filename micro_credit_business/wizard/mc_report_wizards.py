# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

SHEET_REPORT_XMLIDS = {
    'default': 'micro_credit_business.action_report_mc_collection_sheet_default',
    'karim_daily': 'micro_credit_business.action_report_mc_collection_sheet_karim_daily',
    'karim_weekly': 'micro_credit_business.action_report_mc_collection_sheet_karim_weekly',
}

LEDGER_REPORT_XMLIDS = {
    'cash_book': 'micro_credit_business.action_report_mc_cash_book',
    'income_expense': 'micro_credit_business.action_report_mc_income_expense',
    'datewise_income_expense': 'micro_credit_business.action_report_mc_datewise_income_expense',
    'collection_distribution': 'micro_credit_business.action_report_mc_collection_distribution',
    'loan_distribution': 'micro_credit_business.action_report_mc_loan_distribution',
    'saving_return': 'micro_credit_business.action_report_mc_saving_return',
}


class McSheetPrintWizard(models.TransientModel):
    """Print a collection sheet for any date, territory and collector (BR-10).

    The sheet is found by (company, date, collector, territory[, type]) or built
    as a draft, then printed from the record so the order matches the entry screen.
    """
    _name = 'mc.sheet.print.wizard'
    _description = 'Collection Sheet Print Wizard'

    date = fields.Date(required=True, default=fields.Date.context_today)
    territory_id = fields.Many2one('mc.territory', string='Territory', required=True, context={'active_test': False})
    collector_id = fields.Many2one('res.users', string='Collector', help='Empty: the collector assigned on this date.')
    type = fields.Selection(
        selection='_selection_sheet_type',
        string='Sheet Type',
        help='Empty: the first sheet found for the date, collector and territory.',
    )
    format = fields.Selection(
        [
            ('default', 'Collection Sheet (Default)'),
            ('karim_daily', 'Karim Daily'),
            ('karim_weekly', 'Karim Weekly'),
        ],
        string='Format',
        required=True,
        default='default',
    )

    @api.model
    def _selection_sheet_type(self):
        field = self.env['mc.collection.sheet']._fields.get('type')
        if field is None or field.type != 'selection':
            return []
        return field._description_selection(self.env)

    def _get_or_build_sheet(self):
        self.ensure_one()
        Sheet = self.env['mc.collection.sheet']
        collector = self.collector_id or self.territory_id._collector_on(self.date)
        if not collector:
            raise UserError(_('No collector is assigned to %(territory)s on %(date)s.',
                              territory=self.territory_id.display_name, date=self.date))
        domain = [
            ('company_id', '=', self.env.company.id),
            ('date', '=', self.date),
            ('territory_id', '=', self.territory_id.id),
            ('collector_id', '=', collector.id),
        ]
        if self.type:
            domain.append(('type', '=', self.type))
        sheet = Sheet.search(domain, limit=1)
        if sheet:
            return sheet
        raise UserError(_('No collection sheet exists for %(territory)s on %(date)s. '
                          'Generate the collection plan first.',
                          territory=self.territory_id.display_name, date=self.date))

    def action_print(self):
        self.ensure_one()
        sheet = self._get_or_build_sheet()
        action = self.env.ref(SHEET_REPORT_XMLIDS[self.format]).report_action(sheet)
        action['close_on_report_download'] = True
        return action


class McReportWizard(models.TransientModel):
    """One generic filter wizard for the ledger reports (BR-20)."""
    _name = 'mc.report.wizard'
    _description = 'Micro Credit Report Wizard'

    report_type = fields.Selection(
        [
            ('cash_book', 'Daily Cash Book'),
            ('income_expense', 'Income vs Expense'),
            ('datewise_income_expense', 'Date-wise Income & Expense'),
            ('collection_distribution', 'Date-wise Collection & Distribution'),
            ('loan_distribution', 'Loan Distribution List'),
            ('saving_return', 'Saving Return List'),
        ],
        string='Report',
        required=True,
        default='cash_book',
    )
    date_from = fields.Date(
        string='From', required=True,
        default=lambda self: fields.Date.context_today(self).replace(day=1),
    )
    date_to = fields.Date(string='To', required=True, default=fields.Date.context_today)
    company_id = fields.Many2one('res.company', string='Company', required=True, default=lambda self: self.env.company)
    region_ids = fields.Many2many('mc.region', string='Regions', context={'active_test': False})
    territory_ids = fields.Many2many('mc.territory', string='Territories', context={'active_test': False})
    collector_ids = fields.Many2many('res.users', string='Collectors')

    def _get_report_data(self):
        self.ensure_one()
        return {
            'report_type': self.report_type,
            'company_id': self.company_id.id,
            'date_from': fields.Date.to_string(self.date_from),
            'date_to': fields.Date.to_string(self.date_to),
            'region_ids': self.region_ids.ids,
            'territory_ids': self.territory_ids.ids,
            'collector_ids': self.collector_ids.ids,
        }

    def action_print(self):
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_('The start date must be before the end date.'))
        report = self.env.ref(LEDGER_REPORT_XMLIDS[self.report_type])
        action = report.report_action(self, data=self._get_report_data())
        action['close_on_report_download'] = True
        return action

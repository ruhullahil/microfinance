import logging
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

class McPlanningLog(models.Model):
    _name = 'mc.planning.log'
    _description = 'Micro Credit Planning Log'
    _order = 'id desc'
    _rec_name = 'date'

    date = fields.Date(required=True, index=True)
    company_id = fields.Many2one('res.company', required=True, index=True)
    lines_created = fields.Integer()
    holiday_skips = fields.Integer()
    missed = fields.Integer()
    removed = fields.Integer()
    sheets_created = fields.Integer()
    errors = fields.Text()

class McPlanning(models.AbstractModel):
    """Nightly collection planning service (BR-09)."""
    _name = 'mc.planning'
    _description = 'Micro Credit Collection Planning'

    @api.model
    def _cron_generate_collection_plan(self):
        today = fields.Date.context_today(self)
        # the cron runs as OdooBot: iterate every company explicitly
        for company in self.env['res.company'].sudo().search([]):
            self._run_for_company(company, today)
        return True

    @api.model
    def action_generate_now(self):
        """Manual 'Generate now' (managers)."""
        self._cron_generate_collection_plan()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Planning Log'),
            'res_model': 'mc.planning.log',
            'view_mode': 'list,form',
        }

    @api.model
    def _run_for_company(self, company, today):
        stats = {'lines_created': 0, 'holiday_skips': 0, 'missed': 0, 'removed': 0,
                 'sheets_created': 0}
        errors = False
        try:
            with self.env.cr.savepoint():
                planning = self.with_company(company).with_context(
                    allowed_company_ids=[company.id])
                planning._generate_due_lines(company, today, stats)
                planning._update_states(company, today, stats)
                planning._cleanup(company, today, stats)
                planning._sync_draft_sheets(company, today, stats)
        except Exception as exc:  # noqa: BLE001 - one company must not stop the others
            _logger.exception('Collection planning failed for company %s', company.display_name)
            errors = str(exc)
            stats = dict.fromkeys(stats, 0)
        self.env['mc.planning.log'].sudo().create({
            'date': today, 'company_id': company.id, 'errors': errors, **stats})

    @api.model
    def _generate_due_lines(self, company, today, stats):
        lookahead = company.mc_lookahead_days
        horizon = today + timedelta(days=lookahead)
        Holiday = self.env['mc.holiday']
        contracts = self.env['mc.contract'].search([
            ('company_id', '=', company.id), ('state', '=', 'running'),
            ('account_id.active', '=', True), ('next_collection_date', '<=', horizon)])
        existing = defaultdict(set)
        for due in self.env['mc.due.line'].search([
                ('contract_id', 'in', contracts.ids), ('due_date', '<=', horizon)]):
            existing[due.contract_id.id].add(due.due_date)
        vals_list = []
        for contract in contracts:
            interval = max(contract.collection_interval, 1)
            remaining_count = contract.remaining_installment_count
            next_date = contract.next_collection_date
            while next_date <= horizon:
                if Holiday._is_off_day(company, next_date):
                    stats['holiday_skips'] += 1
                else:
                    if next_date not in existing[contract.id]:
                        vals_list.append(contract._planning_values(next_date))
                        existing[contract.id].add(next_date)
                    if remaining_count > 0:
                        remaining_count -= 1
                next_date += timedelta(days=interval)
            contract.write({'next_collection_date': next_date,
                            'remaining_installment_count': remaining_count})
        if vals_list:
            self.env['mc.due.line'].create(vals_list)
        stats['lines_created'] += len(vals_list)

    @api.model
    def _update_states(self, company, today, stats):
        DueLine = self.env['mc.due.line']
        DueLine.search([('company_id', '=', company.id), ('due_date', '=', today),
                        ('state', '=', 'not_mature')]).write({'state': 'mature'})
        missed = DueLine.search([('company_id', '=', company.id), ('due_date', '<', today),
                                 ('state', 'in', ('not_mature', 'mature', 'partial'))])
        missed.write({'state': 'marge'})
        stats['missed'] += len(missed)

    @api.model
    def _cleanup(self, company, today, stats):
        lines = self.env['mc.due.line'].search([
            ('company_id', '=', company.id), ('due_date', '>=', today),
            ('state', 'in', ('not_mature', 'mature')), ('receipt_ids', '=', False),
            '|', ('contract_id.state', 'in', ('closed', 'cancel', 'draft')),
            ('account_id.active', '=', False)])
        lines = lines.filtered(
            lambda l: not l.sheet_line_ids.filtered(lambda sl: sl.sheet_id.state != 'draft'))
        sheets = lines.sheet_line_ids.sheet_id
        stats['removed'] += len(lines)
        lines.unlink()
        # draft sheets left empty are removed too
        sheets.exists().filtered(lambda s: s.state == 'draft' and not s.line_ids).unlink()

    @api.model
    def _sync_draft_sheets(self, company, today, stats):
        """Create / update draft sheets per (date, collector, territory, type), lines in sheet order."""
        Sheet = self.env['mc.collection.sheet']
        Line = self.env['mc.collection.line']
        dues = self.env['mc.due.line'].search([
            ('company_id', '=', company.id), ('due_date', '>=', today),
            ('sheet_line_ids', '=', False), ('state', 'in', ('not_mature', 'mature'))],
            order='due_date, sequence, id')
        groups = defaultdict(lambda: self.env['mc.due.line'])
        for due in dues:
            groups[(due.due_date, due.collector_id.id, due.territory_id.id, due.type)] += due
        for (date, collector_id, territory_id, type_), group in groups.items():
            sheet = Sheet.search([
                ('company_id', '=', company.id), ('date', '=', date), ('collector_id', '=', collector_id),
                ('territory_id', '=', territory_id), ('type', '=', type_)], limit=1)
            if sheet and sheet.state != 'draft':
                continue  # already posted / cancelled: never touched by planning
            if not sheet:
                sheet = Sheet.create({
                    'company_id': company.id, 'date': date, 'collector_id': collector_id,
                    'territory_id': territory_id, 'region_id': group[:1].region_id.id, 'type': type_})
                stats['sheets_created'] += 1
            Line.create([{
                'sheet_id': sheet.id,
                'sequence': due.sequence,
                'account_id': due.account_id.id,
                'contract_id': due.contract_id.id,
                'due_line_id': due.id,
            } for due in group])

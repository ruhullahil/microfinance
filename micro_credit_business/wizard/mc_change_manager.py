from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Unpaid states of mc.due.line that may be re-assigned. Partially paid and paid lines
# already have posted receipts and are never moved.
MOVABLE_DUE_STATES = ('not_mature', 'mature')


def _mc_target_sheet(env, sheet, collector, territory):
    """Return the draft sheet for (date, collector, territory, type), creating it if needed.
    Returns an empty recordset when a non-draft sheet already holds that slot."""
    # sudo: moving lines is a manager action that must see every sheet
    Sheet = env['mc.collection.sheet'].sudo()
    target = Sheet.search([
        ('date', '=', sheet.date), ('collector_id', '=', collector.id),
        ('territory_id', '=', territory.id), ('type', '=', sheet.type),
        ('company_id', '=', sheet.company_id.id)], limit=1)
    if target:
        return target if target.state == 'draft' else Sheet.browse()
    return Sheet.create({
        'date': sheet.date,
        'collector_id': collector.id,
        'territory_id': territory.id,
        'region_id': territory.region_id.id,
        'type': sheet.type,
        'company_id': sheet.company_id.id,
    })


def _mc_regroup_sheet_lines(env, sheets, territory, accounts=None):
    """Move lines of draft ``sheets`` to the sheet of ``territory``'s collector of that date.
    Only draft sheets are touched. ``accounts`` limits the moved lines to given mc.account."""
    moved = 0
    for sheet in sheets.sudo().filtered(lambda s: s.state == 'draft'):
        collector = territory._collector_on(sheet.date)
        lines = sheet.line_ids
        if accounts is not None:
            lines = lines.filtered(lambda line: line.account_id in accounts)
        if not lines or not collector:
            continue
        if sheet.collector_id == collector and sheet.territory_id == territory:
            continue
        target = _mc_target_sheet(env, sheet, collector, territory)
        if not target:
            continue
        lines.write({'sheet_id': target.id})
        moved += len(lines)
        if not sheet.line_ids:
            sheet.unlink()
    return moved


class McChangeManager(models.TransientModel):
    _name = 'mc.change.manager'
    _description = "Change Territory Manager"

    territory_id = fields.Many2one('mc.territory', required=True)
    current_manager_id = fields.Many2one(related='territory_id.manager_id', string="Current Manager")
    user_id = fields.Many2one('res.users', string="New Manager", required=True)
    date = fields.Date(string="Effective Date", required=True, default=fields.Date.context_today)
    reason = fields.Char()
    due_line_count = fields.Integer(string="Due Lines to Move", compute='_compute_preview')
    sheet_line_count = fields.Integer(string="Draft Sheet Lines to Move", compute='_compute_preview')
    warning = fields.Char(compute='_compute_preview')

    def _due_lines_to_move(self):
        self.ensure_one()
        if not self.territory_id or not self.date or 'mc.due.line' not in self.env:
            return self.env['mc.due.line'] if 'mc.due.line' in self.env else False
        return self.env['mc.due.line'].sudo().search([
            ('territory_id', '=', self.territory_id.id), ('due_date', '>=', self.date),
            ('state', 'in', MOVABLE_DUE_STATES), ('collector_id', '!=', self.user_id.id)])

    def _draft_sheet_lines_to_move(self):
        self.ensure_one()
        if not self.territory_id or not self.date or 'mc.collection.sheet' not in self.env:
            return False
        sheets = self.env['mc.collection.sheet'].sudo().search([
            ('territory_id', '=', self.territory_id.id), ('date', '>=', self.date),
            ('state', '=', 'draft'), ('collector_id', '!=', self.user_id.id)])
        return sheets.line_ids

    @api.depends('territory_id', 'user_id', 'date')
    def _compute_preview(self):
        today = fields.Date.context_today(self)
        for wiz in self:
            wiz.due_line_count = len(wiz._due_lines_to_move() or [])
            wiz.sheet_line_count = len(wiz._draft_sheet_lines_to_move() or [])
            warning = False
            if wiz.date and wiz.date < today:
                warning = _("The effective date is in the past. Posted documents are never changed.")
            wiz.warning = warning

    def action_apply(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        if self.date < today and not self.env.user.has_group('micro_credit_business.group_mc_manager'):
            raise UserError(_("Only a Micro Credit Manager can back-date a manager change."))
        if self.user_id == self.territory_id._collector_on(self.date):
            raise UserError(_("%(user)s already manages this territory on that date.", user=self.user_id.name))
        territory = self.territory_id
        # The assignment model enforces the back-date limit (last posted sheet)
        self.env['mc.territory.assignment'].create({
            'territory_id': territory.id,
            'user_id': self.user_id.id,
            'date_from': self.date,
            'reason': self.reason,
        })
        due_moved = 0
        sheet_moved = 0
        # sudo: a manager change re-assigns documents owned by other users
        if 'mc.due.line' in self.env:
            due_lines = self.env['mc.due.line'].sudo().search([
                ('territory_id', '=', territory.id), ('due_date', '>=', self.date),
                ('state', 'in', MOVABLE_DUE_STATES)])
            for line in due_lines:
                collector = territory._collector_on(line.due_date)
                if collector and line.collector_id != collector:
                    line.collector_id = collector
                    due_moved += 1
        if 'mc.collection.sheet' in self.env:
            sheets = self.env['mc.collection.sheet'].sudo().search([
                ('territory_id', '=', territory.id), ('date', '>=', self.date), ('state', '=', 'draft')])
            sheet_moved = _mc_regroup_sheet_lines(self.env, sheets, territory)
        territory.message_post(body=_(
            "Manager changed to %(user)s effective %(date)s: %(due)s due line(s) and %(lines)s draft sheet "
            "line(s) moved. %(reason)s",
            user=self.user_id.name, date=self.date, due=due_moved, lines=sheet_moved, reason=self.reason or ""))
        return {'type': 'ir.actions.act_window_close'}


class McChangeMemberTerritory(models.TransientModel):
    _name = 'mc.change.member.territory'
    _description = "Change Member Territory"

    partner_id = fields.Many2one('res.partner', string="Member", required=True, domain="[('is_mc_member', '=', True)]")
    old_territory_id = fields.Many2one(related='partner_id.mc_territory_id', string="Current Territory")
    territory_id = fields.Many2one('mc.territory', string="New Territory", required=True)
    date = fields.Date(string="Effective Date", required=True, default=fields.Date.context_today)
    reason = fields.Char()
    due_line_count = fields.Integer(string="Due Lines to Move", compute='_compute_preview')
    sheet_line_count = fields.Integer(string="Draft Sheet Lines to Move", compute='_compute_preview')
    warning = fields.Char(compute='_compute_preview')

    def _due_lines_to_move(self):
        self.ensure_one()
        if 'mc.due.line' not in self.env or not self.partner_id or not self.date:
            return False
        return self.env['mc.due.line'].sudo().search([
            ('account_id.partner_id', '=', self.partner_id.id), ('due_date', '>=', self.date),
            ('state', 'in', MOVABLE_DUE_STATES)])

    def _sheet_lines_to_move(self):
        self.ensure_one()
        if 'mc.collection.sheet' not in self.env or not self.partner_id or not self.date:
            return False
        return self.env['mc.collection.line'].sudo().search([
            ('account_id.partner_id', '=', self.partner_id.id), ('sheet_id.date', '>=', self.date),
            ('sheet_id.state', '=', 'draft')])

    @api.depends('partner_id', 'territory_id', 'date')
    def _compute_preview(self):
        today = fields.Date.context_today(self)
        for wiz in self:
            wiz.due_line_count = len(wiz._due_lines_to_move() or [])
            wiz.sheet_line_count = len(wiz._sheet_lines_to_move() or [])
            wiz.warning = _("The effective date is in the past. Posted documents are never changed.") \
                if wiz.date and wiz.date < today else False

    def action_apply(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        partner = self.partner_id
        old = partner.mc_territory_id
        if self.date < today:
            if not self.env.user.has_group('micro_credit_business.group_mc_manager'):
                raise UserError(_("Only a Micro Credit Manager can back-date a territory change."))
            limit = self.env['mc.territory.assignment']._last_posted_sheet_date(old) if old else False
            if limit and self.date <= limit:
                raise UserError(_(
                    "The effective date cannot be on or before the last posted collection sheet "
                    "of the current territory (%(date)s).", date=limit))
        if old == self.territory_id:
            raise UserError(_("The member already belongs to this territory."))
        territory = self.territory_id
        accounts = partner.mc_account_ids
        # sudo: moving unpaid documents of a member is a manager action across users
        partner.sudo().mc_territory_id = territory
        due_moved = 0
        if 'mc.due.line' in self.env:
            for line in self._due_lines_to_move():
                line.write({
                    'territory_id': territory.id,
                    'region_id': territory.region_id.id,
                    'collector_id': territory._collector_on(line.due_date).id,
                })
                due_moved += 1
        sheet_moved = 0
        if 'mc.collection.sheet' in self.env:
            sheets = self._sheet_lines_to_move().sheet_id
            sheet_moved = _mc_regroup_sheet_lines(self.env, sheets, territory, accounts=accounts)
        partner.message_post(body=_(
            "Territory changed from %(old)s to %(new)s effective %(date)s: %(due)s due line(s) and "
            "%(lines)s draft sheet line(s) moved. %(reason)s",
            old=old.display_name or "-", new=territory.display_name, date=self.date,
            due=due_moved, lines=sheet_moved, reason=self.reason or ""))
        return {'type': 'ir.actions.act_window_close'}

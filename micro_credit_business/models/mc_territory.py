from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


def _mc_references(records, skip_models=()):
    """Return ``{model_name: count}`` of stored many2one references to ``records``.

    Used to block deletion of regions / territories that are used anywhere
    (members, accounts, contracts, due lines, sheets, journal entries ...).
    """
    # sudo: the check must see every record, whatever the record rules of the user
    fields_ = records.env['ir.model.fields'].sudo().search([
        ('relation', '=', records._name), ('ttype', '=', 'many2one'), ('store', '=', True)])
    result = {}
    for field in fields_:
        if field.model in skip_models or field.model not in records.env:
            continue
        model = records.env[field.model]
        if model._transient or model._abstract or field.name not in model._fields:
            continue
        count = model.sudo().with_context(active_test=False).search_count([(field.name, 'in', records.ids)])
        if count:
            result[field.model] = count
    return result


class McRegion(models.Model):
    _name = 'mc.region'
    _description = "Micro Credit Region"
    _inherit = ['mail.thread']
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(required=True, tracking=True)
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company, index=True)
    manager_id = fields.Many2one('res.users', string="Regional Manager", tracking=True)
    active = fields.Boolean(default=True, tracking=True)
    territory_ids = fields.One2many('mc.territory', 'region_id', string="Territories")
    analytic_account_id = fields.Many2one(
        'account.analytic.account', string="Analytic Account", copy=False, readonly=True, ondelete='restrict')

    _code_company_uniq = models.Constraint(
        'unique(company_id, code)', "The region code must be unique per company.")

    @api.model_create_multi
    def create(self, vals_list):
        regions = super().create(vals_list)
        for region in regions:
            region._mc_create_analytic()
        return regions

    def _mc_create_analytic(self):
        self.ensure_one()
        company = self.company_id
        if not company.mc_region_plan_id:
            company._mc_ensure_plans()
        # sudo: analytic accounts are technical records managed by the module
        account = self.env['account.analytic.account'].sudo().create({
            'name': self.name,
            'plan_id': company.mc_region_plan_id.id,
            'company_id': company.id,
        })
        self.analytic_account_id = account

    def write(self, vals):
        if 'active' in vals and not vals['active']:
            for region in self:
                active_territories = region.territory_ids.filtered('active')
                if active_territories:
                    raise UserError(_(
                        "Region %(region)s cannot be archived while it has active territories: %(names)s",
                        region=region.display_name, names=", ".join(active_territories.mapped('name'))))
        res = super().write(vals)
        if 'name' in vals or 'active' in vals:
            for region in self.filtered('analytic_account_id'):
                analytic_vals = {'name': region.name}
                if 'active' in vals:
                    analytic_vals['active'] = region.active
                region.analytic_account_id.sudo().write(analytic_vals)
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_referenced(self):
        for region in self:
            refs = _mc_references(region)
            if refs:
                raise UserError(_(
                    "Region %(name)s is in use (%(refs)s) and cannot be deleted. Archive it instead.",
                    name=region.display_name, refs=", ".join(refs)))


class McTerritory(models.Model):
    _name = 'mc.territory'
    _description = "Micro Credit Territory"
    _inherit = ['mail.thread']
    _order = 'name, id'
    _check_company_auto = True

    name = fields.Char(required=True, tracking=True)
    code = fields.Char(required=True, tracking=True)
    region_id = fields.Many2one(
        'mc.region', string="Region", required=True, index=True, tracking=True, check_company=True)
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company, index=True)
    active = fields.Boolean(default=True, tracking=True)
    area_size = fields.Float(string="Area Size")
    description = fields.Text()
    assignment_ids = fields.One2many('mc.territory.assignment', 'territory_id', string="Manager History")
    manager_id = fields.Many2one(
        'res.users', string="Current Manager", compute='_compute_manager_id',
        search='_search_manager_id')
    collector_ids = fields.Many2many(
        'res.users', 'mc_territory_collector_rel', 'territory_id', 'user_id', string="Extra Collectors")
    cash_journal_id = fields.Many2one(
        'account.journal', string="Cash Journal", check_company=True, domain="[('type', '=', 'cash')]")
    analytic_account_id = fields.Many2one(
        'account.analytic.account', string="Analytic Account", copy=False, readonly=True, ondelete='restrict')

    _code_company_uniq = models.Constraint(
        'unique(company_id, code)', "The territory code must be unique per company.")

    @api.depends('assignment_ids.user_id', 'assignment_ids.date_from', 'assignment_ids.date_to')
    def _compute_manager_id(self):
        today = fields.Date.context_today(self)
        for territory in self:
            territory.manager_id = territory._collector_on(today)

    def _search_manager_id(self, operator, value):
        if operator not in ('=', '!=', 'in', 'not in'):
            raise UserError(_("Unsupported search on the current manager."))
        today = fields.Date.context_today(self)
        if isinstance(value, (str, bytes)) or not hasattr(value, '__iter__'):
            values = [value]
        else:
            values = list(value)  # the ORM may pass an OrderedSet / any iterable
        user_ids = [v for v in values if v]
        has_false = len(user_ids) != len(values)
        # sudo: the history is read whatever the record rules of the caller
        current = self.env['mc.territory.assignment'].sudo().search(self._current_assignment_domain(today))
        matching = current.filtered(lambda a: a.user_id.id in user_ids).territory_id
        positive = [('id', 'in', matching.ids)]
        if has_false:
            positive = ['|'] + positive + [('id', 'not in', current.territory_id.ids)]
        if operator in ('!=', 'not in'):
            return ['!'] + positive
        return positive

    @api.model
    def _current_assignment_domain(self, date):
        return [('date_from', '<=', date), '|', ('date_to', '=', False), ('date_to', '>=', date)]

    def _collector_on(self, date):
        """Return the res.users who manages/collects the territory on ``date``."""
        self.ensure_one()
        date = date or fields.Date.context_today(self)
        # sudo: reading the history must not depend on the record rules of the caller
        assignments = self.sudo().assignment_ids.filtered(
            lambda a: a.date_from and a.date_from <= date and (not a.date_to or a.date_to >= date))
        assignment = assignments.sorted('date_from', reverse=True)[:1]
        return self.env['res.users'].browse(assignment.user_id.id)

    @api.model_create_multi
    def create(self, vals_list):
        territories = super().create(vals_list)
        for territory in territories:
            territory._mc_create_analytic()
        return territories

    def _mc_create_analytic(self):
        self.ensure_one()
        company = self.company_id
        if not company.mc_territory_plan_id:
            company._mc_ensure_plans()
        # sudo: analytic accounts are technical records managed by the module
        account = self.env['account.analytic.account'].sudo().create({
            'name': self.name,
            'plan_id': company.mc_territory_plan_id.id,
            'company_id': company.id,
        })
        self.analytic_account_id = account

    def _mc_archive_blockers(self):
        """Return a list of text lines describing what blocks archiving."""
        self.ensure_one()
        lines = []
        members = self.env['res.partner'].sudo().search(
            [('mc_territory_id', '=', self.id), ('is_mc_member', '=', True)])
        if members:
            lines.append(_("%(count)s active member(s)", count=len(members)))
        if 'mc.contract' in self.env:
            running = self.env['mc.contract'].sudo().search_count(
                [('territory_id', '=', self.id), ('state', '=', 'running')])
            if running:
                lines.append(_("%(count)s running contract(s)", count=running))
        return lines

    def write(self, vals):
        if 'active' in vals and not vals['active']:
            for territory in self.filtered('active'):
                blockers = territory._mc_archive_blockers()
                if blockers:
                    raise UserError(_(
                        "Territory %(name)s cannot be archived: %(blockers)s.",
                        name=territory.display_name, blockers="; ".join(blockers)))
        res = super().write(vals)
        if 'name' in vals or 'active' in vals:
            for territory in self.filtered('analytic_account_id'):
                analytic_vals = {'name': territory.name}
                if 'active' in vals:
                    analytic_vals['active'] = territory.active
                territory.analytic_account_id.sudo().write(analytic_vals)
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_referenced(self):
        for territory in self:
            refs = _mc_references(territory, skip_models=('mc.territory.assignment',))
            if refs:
                raise UserError(_(
                    "Territory %(name)s is in use (%(refs)s) and cannot be deleted. Archive it instead.",
                    name=territory.display_name, refs=", ".join(refs)))

    def action_change_manager(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Change Manager"),
            'res_model': 'mc.change.manager',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_territory_id': self.id},
        }


class McTerritoryAssignment(models.Model):
    _name = 'mc.territory.assignment'
    _description = "Territory Manager Assignment"
    _order = 'territory_id, date_from desc, id desc'

    territory_id = fields.Many2one(
        'mc.territory', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='territory_id.company_id', store=True, index=True)
    user_id = fields.Many2one('res.users', string="Manager", required=True, index=True)
    date_from = fields.Date(string="Effective From", required=True, default=fields.Date.context_today)
    date_to = fields.Date(string="Effective To", compute='_compute_date_to', store=True)
    reason = fields.Char()

    _territory_date_uniq = models.UniqueIndex(
        '(territory_id, date_from)',
        "A territory can have only one assignment starting on a given date.")

    @api.depends('date_from', 'territory_id.assignment_ids.date_from')
    def _compute_date_to(self):
        for rec in self:
            later = [a.date_from for a in rec.territory_id.assignment_ids
                     if a.date_from and rec.date_from and a.date_from > rec.date_from]
            rec.date_to = min(later) - timedelta(days=1) if later else False

    @api.constrains('territory_id', 'date_from')
    def _check_no_overlap(self):
        # The end of each period is derived from the next start, so periods can only
        # overlap when two assignments share the same start date.
        for rec in self:
            same = self.search_count([
                ('territory_id', '=', rec.territory_id.id),
                ('date_from', '=', rec.date_from), ('id', '!=', rec.id)])
            if same:
                raise ValidationError(_(
                    "Territory %(name)s already has an assignment starting on %(date)s.",
                    name=rec.territory_id.display_name, date=rec.date_from))

    @api.model
    def _last_posted_sheet_date(self, territory):
        if 'mc.collection.sheet' not in self.env:
            return False
        # sudo: the limit is global, whatever the sheets the user can see
        sheet = self.env['mc.collection.sheet'].sudo().search(
            [('territory_id', '=', territory.id), ('state', '=', 'posted')], order='date desc', limit=1)
        return sheet.date

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            territory = self.env['mc.territory'].browse(vals.get('territory_id'))
            date_from = fields.Date.to_date(vals.get('date_from')) or fields.Date.context_today(self)
            if territory and territory.sudo().assignment_ids and not self.env.context.get('mc_skip_backdate_check'):
                limit = self._last_posted_sheet_date(territory)
                if limit and date_from <= limit:
                    raise ValidationError(_(
                        "The effective date cannot be on or before the last posted collection sheet "
                        "of the territory (%(date)s).", date=limit))
        assignments = super().create(vals_list)
        for assignment in assignments:
            assignment.territory_id.message_post(body=_(
                "Manager %(user)s assigned from %(date)s. %(reason)s",
                user=assignment.user_id.name, date=assignment.date_from, reason=assignment.reason or ""))
        return assignments

    def write(self, vals):
        if {'territory_id', 'user_id', 'date_from'} & set(vals):
            today = fields.Date.context_today(self)
            if any(rec.date_from <= today for rec in self):
                raise UserError(_("Assignments that already started cannot be edited. Add a new assignment instead."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_started(self):
        today = fields.Date.context_today(self)
        if any(rec.date_from <= today for rec in self):
            raise UserError(_("Assignments that already started cannot be deleted."))

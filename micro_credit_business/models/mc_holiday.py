from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

WEEKDAYS = [
    ('0', "Monday"), ('1', "Tuesday"), ('2', "Wednesday"), ('3', "Thursday"),
    ('4', "Friday"), ('5', "Saturday"), ('6', "Sunday"),
]


class McHoliday(models.Model):
    _name = 'mc.holiday'
    _description = "Holiday / Weekend"
    _order = 'is_weekend desc, week_day, date'
    _check_company_auto = True

    name = fields.Char(required=True)
    is_weekend = fields.Boolean(default=False)
    week_day = fields.Selection(WEEKDAYS)
    date = fields.Date()
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)

    _company_date_uniq = models.Constraint(
        'unique(company_id, date)', "A holiday already exists for this date and company.")
    _company_week_day_uniq = models.Constraint(
        'unique(company_id, week_day)', "This weekday is already configured for the company.")

    @api.constrains('is_weekend', 'week_day', 'date')
    def _check_definition(self):
        for rec in self:
            if rec.is_weekend and not rec.week_day:
                raise ValidationError(_("A weekend needs a weekday."))
            if not rec.is_weekend and not rec.date:
                raise ValidationError(_("A holiday needs a date."))

    @api.model
    def _is_off_day(self, company, date):
        """True when ``date`` is a holiday or a weekend for ``company``."""
        date = fields.Date.to_date(date) or fields.Date.context_today(self)
        # sudo: used by the planning cron and collectors who cannot read the configuration
        holidays = self.sudo().search([
            ('company_id', '=', company.id), '|',
            '&', ('is_weekend', '=', True), ('week_day', '=', str(date.weekday())),
            ('date', '=', date)], limit=1)
        return bool(holidays)

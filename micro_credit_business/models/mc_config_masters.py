from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class McDurationType(models.Model):
    _name = 'mc.duration.type'
    _description = "Loan Duration Type"
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    duration_in_days = fields.Integer(string="Duration (days)", required=True)
    sequence = fields.Integer(default=10)
    description = fields.Text()
    active = fields.Boolean(default=True)

    _duration_positive = models.Constraint('CHECK(duration_in_days > 0)', "Duration must be greater than 0.")


class McCollectionType(models.Model):
    _name = 'mc.collection.type'
    _description = "Collection Type"
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    duration_in_days = fields.Integer(string="Interval (days)", required=True)
    sequence = fields.Integer(default=10)
    description = fields.Text()
    active = fields.Boolean(default=True)

    _duration_positive = models.Constraint('CHECK(duration_in_days > 0)', "Interval must be greater than 0.")


class McAccountType(models.Model):
    _name = 'mc.account.type'
    _description = "Account Type"
    _order = 'sequence, id'

    name = fields.Char(required=True, translate=True)
    validity = fields.Integer(string="Validity (days)", help="0 means no expiry.")
    sequence = fields.Integer(default=10)
    description = fields.Text()
    active = fields.Boolean(default=True)


class McPricing(models.Model):
    _name = 'mc.pricing'
    _description = "Pricing Matrix"
    _order = 'duration_type_id, collection_type_id, id'
    _check_company_auto = True
    _rec_names_search = ['duration_type_id', 'collection_type_id']

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True)
    duration_type_id = fields.Many2one('mc.duration.type', required=True, ondelete='restrict')
    collection_type_id = fields.Many2one('mc.collection.type', required=True, ondelete='restrict')
    interest_rate = fields.Float(string="Interest Rate (%)", required=True)
    penalty_rate = fields.Float(string="Penalty Rate (%)")
    installment_count = fields.Integer(required=True)
    savings_interest_rate = fields.Float(string="Savings Interest Rate (%)")
    dps_interest_rate = fields.Float(string="DPS Interest Rate (%)")
    default_actual_installment = fields.Float(
        string="Default Actual Installment", help="Pre-fills the actual amount collected per visit.")
    active = fields.Boolean(default=True)

    _uniq_company_duration_collection = models.Constraint(
        'unique(company_id, duration_type_id, collection_type_id)',
        "This duration and collection type combination already exists.")

    @api.constrains('installment_count')
    def _check_installment_count(self):
        for rec in self:
            if rec.installment_count <= 0:
                raise ValidationError(_("The installment count must be greater than 0."))

    @api.depends('duration_type_id', 'collection_type_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s / %s" % (rec.duration_type_id.name or "", rec.collection_type_id.name or "")

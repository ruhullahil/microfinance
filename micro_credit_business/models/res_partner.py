import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

NID_LENGTHS = (10, 13, 17)
MOBILE_RE = re.compile(r'^01[3-9]\d{8}$')


def mc_normalise_mobile(value):
    """Return a Bangladesh mobile as ``01XXXXXXXXX`` when it can be recognised."""
    if not value:
        return value
    number = re.sub(r'[\s\-().]', '', value)
    if number.startswith('+880'):
        number = '0' + number[4:]
    elif number.startswith('880') and len(number) == 13:
        number = '0' + number[3:]
    elif re.fullmatch(r'1[3-9]\d{8}', number):
        number = '0' + number
    return number


class McPartnerNominee(models.Model):
    _name = 'mc.partner.nominee'
    _description = "Member Nominee"
    _order = 'id'

    partner_id = fields.Many2one('res.partner', required=True, ondelete='cascade', index=True)
    name = fields.Char(required=True)
    relation = fields.Char(required=True)
    percent = fields.Float(string="Percent (%)", required=True, default=100.0)
    nid = fields.Char(string="NID")

    @api.constrains('percent', 'nid')
    def _check_nominee(self):
        for rec in self:
            if rec.percent <= 0 or rec.percent > 100:
                raise ValidationError(_("Nominee percent must be between 0 and 100."))
            if rec.nid and not rec.nid.isdigit():
                raise ValidationError(_("Nominee NID must contain digits only."))


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # Odoo 20 has no standard mobile field on partners
    mobile = fields.Char(string="Mobile")
    is_mc_member = fields.Boolean(string="Micro Credit Member", tracking=True)
    mc_code = fields.Char(string="Member Code", copy=False, index='btree_not_null')
    nid_no = fields.Char(string="NID", copy=False, index='btree_not_null')
    father_name = fields.Char(string="Father/Husband Name")
    mother_name = fields.Char(string="Mother Name")
    mc_territory_id = fields.Many2one('mc.territory', string="Territory", tracking=True, index='btree_not_null')
    mc_nominee_ids = fields.One2many('mc.partner.nominee', 'partner_id', string="Nominees")
    mc_account_ids = fields.One2many('mc.account', 'partner_id', string="Accounts")

    _rec_names_search = ['complete_name', 'email', 'ref', 'vat', 'mc_code', 'nid_no', 'mobile']

    _mc_code_company_uniq = models.UniqueIndex(
        '(COALESCE(company_id, 0), mc_code) WHERE (is_mc_member IS TRUE)',
        "The member code must be unique per company.")
    _mc_nid_company_uniq = models.UniqueIndex(
        '(COALESCE(company_id, 0), nid_no) WHERE (is_mc_member IS TRUE)',
        "The NID must be unique per company.")

    # ---------------------------------------------------------------- display
    @api.depends('is_mc_member', 'mc_code')
    @api.depends_context('formatted_display_name')
    def _compute_display_name(self):
        super()._compute_display_name()
        for partner in self:
            if partner.is_mc_member and partner.mc_code and not self.env.context.get('formatted_display_name'):
                partner.display_name = "%s (%s)" % (partner.display_name, partner.mc_code)

    # ------------------------------------------------------------- validations
    @api.constrains('is_mc_member', 'mc_code', 'nid_no', 'father_name', 'mother_name', 'mobile',
                    'mc_territory_id', 'street', 'city', 'mc_nominee_ids')
    def _check_mc_member(self):
        for partner in self.filtered('is_mc_member'):
            required = [
                ('mc_code', _("Member Code")), ('nid_no', _("NID")),
                ('father_name', _("Father/Husband Name")), ('mother_name', _("Mother Name")),
                ('mobile', _("Mobile")), ('mc_territory_id', _("Territory")),
                ('street', _("Street")), ('city', _("City")),
            ]
            missing = [label for fname, label in required if not partner[fname]]
            if missing:
                raise ValidationError(_(
                    "Member %(name)s is missing required information: %(fields)s.",
                    name=partner.name or "", fields=", ".join(missing)))
            if not partner.nid_no.isdigit() or len(partner.nid_no) not in NID_LENGTHS:
                raise ValidationError(_("NID must contain digits only and have 10, 13 or 17 digits."))
            if not MOBILE_RE.match(partner.mobile):
                raise ValidationError(_("Mobile must be a valid Bangladesh number such as 01XXXXXXXXX."))
            partner._mc_check_nominees()

    def _mc_check_nominees(self):
        self.ensure_one()
        nominees = self.mc_nominee_ids
        if not nominees:
            if self.env.company.mc_nominee_required or self.company_id.mc_nominee_required:
                raise ValidationError(_("A member needs at least one nominee."))
            return
        if any(n.percent <= 0 for n in nominees):
            raise ValidationError(_("Each nominee percent must be greater than 0."))
        if abs(sum(nominees.mapped('percent')) - 100.0) > 0.001:
            raise ValidationError(_("The nominee percentages must total exactly 100%."))

    @api.onchange('mobile')
    def _onchange_mc_mobile(self):
        if self.is_mc_member and self.mobile:
            self.mobile = mc_normalise_mobile(self.mobile)
            domain = [('is_mc_member', '=', True), ('mobile', '=', self.mobile)]
            if self._origin:
                domain.append(('id', '!=', self._origin.id))
            if self.search_count(domain):
                return {'warning': {
                    'title': _("Duplicate mobile"),
                    'message': _("Another member already uses this mobile number.")}}

    @api.onchange('nid_no')
    def _onchange_mc_nid(self):
        if self.is_mc_member and self.nid_no and self.nid_no.isdigit() and len(self.nid_no) == 17:
            return {'warning': {
                'title': _("17-digit number"),
                'message': _("17 digits may be a birth registration number. Check that it is the right document.")}}

    # ------------------------------------------------------------ create/write
    @api.model
    def _mc_clean_vals(self, vals):
        if vals.get('mobile'):
            vals['mobile'] = mc_normalise_mobile(vals['mobile'])
        for fname in ('nid_no', 'mc_code'):
            if vals.get(fname):
                vals[fname] = vals[fname].strip()
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('is_mc_member'):
                self._mc_clean_vals(vals)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('is_mc_member') or (self and all(self.mapped('is_mc_member')) and 'is_mc_member' not in vals):
            vals = self._mc_clean_vals(dict(vals))
        if 'active' in vals and not vals['active']:
            self.filtered('is_mc_member')._mc_check_can_archive()
        return super().write(vals)

    def _mc_check_can_archive(self):
        for partner in self:
            accounts = partner.mc_account_ids
            if not accounts:
                continue
            running = accounts.filtered('current_loan_id') or accounts.filtered('current_dps_id')
            if running:
                raise UserError(_(
                    "Member %(name)s has a running contract and cannot be archived.", name=partner.display_name))
            rounding = partner.company_id.currency_id.rounding or self.env.company.currency_id.rounding
            if any(abs(a.savings_balance) >= rounding or abs(a.dps_balance) >= rounding for a in accounts):
                raise UserError(_(
                    "Member %(name)s has a savings/DPS balance and cannot be archived.",
                    name=partner.display_name))

    def action_open_mc_accounts(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Accounts"),
            'res_model': 'mc.account',
            'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }

    def action_mc_change_territory(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Change Territory"),
            'res_model': 'mc.change.member.territory',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_partner_id': self.id},
        }

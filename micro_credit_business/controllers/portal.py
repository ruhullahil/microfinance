# -*- coding: utf-8 -*-
from werkzeug.exceptions import NotFound

from odoo import _, http
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal


class MicroCreditPortal(CustomerPortal):

    def _mc_partner(self):
        return request.env.user.partner_id.commercial_partner_id

    def _mc_account_domain(self, partner):
        return [('partner_id', '=', partner.id)]

    def _prepare_portal_counter_values(self, counter):
        if counter == 'mc_account_count':
            # Portal users have no ACL on mc.account. The domain pins the result to the
            # member's own partner, so reading with sudo exposes nothing else.
            return 'mc.account', self._mc_account_domain(self._mc_partner()), 'sudo'
        return super()._prepare_portal_counter_values(counter)

    def _mc_check_account(self, account_id):
        """Return the mc.account (sudo) if it belongs to the logged-in member, else 404."""
        # sudo: portal users have no read rights on mc.account; the ownership check below is the gate.
        account = request.env['mc.account'].sudo().browse(account_id).exists()
        if not account or account.partner_id.commercial_partner_id != self._mc_partner():
            raise NotFound()
        return account

    @http.route(['/my/microcredit', '/my/microcredit/page/<int:page>'], type='http', auth='user', website=True)
    def portal_my_microcredit(self, page=1, **kw):
        partner = self._mc_partner()
        # sudo: same justification as above; the domain restricts the list to the member's own accounts.
        accounts = request.env['mc.account'].sudo().search(
            self._mc_account_domain(partner), order='name'
        )
        values = self._prepare_portal_layout_values()
        values.update({
            'page_name': 'microcredit',
            'accounts': accounts,
            'title': _('Micro Credit Accounts'),
        })
        return request.render('micro_credit_business.portal_my_microcredit', values)

    @http.route(['/my/microcredit/<int:account_id>'], type='http', auth='user', website=True)
    def portal_my_microcredit_account(self, account_id, **kw):
        account = self._mc_check_account(account_id)
        contract = account.current_loan_id
        receipts = request.env['mc.receipt'].sudo().search(
            [('account_id', '=', account.id), ('state', '=', 'posted')],
            order='date desc, id desc',
            limit=10,
        )
        values = self._prepare_portal_layout_values()
        values.update({
            'page_name': 'microcredit_account',
            'account': account,
            'contract': contract,
            'receipts': receipts,
            'title': account.name,
        })
        return request.render('micro_credit_business.portal_my_microcredit_account', values)

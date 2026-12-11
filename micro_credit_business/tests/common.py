from datetime import timedelta
from itertools import count

from odoo import Command, fields
from odoo.tests import TransactionCase
from odoo.tests.common import new_test_user

_seq = count(1)


class McCommon(TransactionCase):
    """Fixtures shared by the Micro Credit integration tests."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company._mc_setup_accounting()
        cls.today = fields.Date.today()
        cls.start = cls.today - timedelta(days=300)

        cls.user_a = new_test_user(cls.env, login='mc_user_a', groups='micro_credit_business.group_mc_collector')
        cls.user_b = new_test_user(cls.env, login='mc_user_b', groups='micro_credit_business.group_mc_collector')
        cls.user_mgr = new_test_user(cls.env, login='mc_user_mgr', groups='micro_credit_business.group_mc_manager')

        cls.region = cls.env['mc.region'].create({'name': 'Region 1', 'code': 'R1'})
        cls.territory = cls._make_territory('T-A', cls.user_a)
        cls.territory_b = cls._make_territory('T-B', cls.user_b)

        cls.duration = cls.env['mc.duration.type'].create({'name': '24 weeks', 'duration_in_days': 168})
        cls.collection_type = cls.env['mc.collection.type'].create({'name': 'Weekly', 'duration_in_days': 7})
        cls.pricing = cls.env['mc.pricing'].create({
            'duration_type_id': cls.duration.id, 'collection_type_id': cls.collection_type.id,
            'interest_rate': 15.0, 'installment_count': 24, 'default_actual_installment': 60.0,
            'savings_interest_rate': 12.0,
        })
        cls.account_type = cls.env['mc.account.type'].create({'name': 'General'})

        acc = cls.env['account.account']
        find = lambda code: acc.search([('code', '=', code), ('company_ids', 'in', cls.company.id)], limit=1)  # noqa: E731
        cls.acc_receivable = cls.company.mc_receivable_account_id
        cls.acc_unearned = cls.company.mc_unearned_account_id
        cls.acc_savings = cls.company.mc_savings_account_id
        cls.acc_income = cls.company.mc_interest_income_account_id
        cls.acc_loss = cls.company.mc_loan_loss_account_id
        cls.acc_diff = cls.company.mc_cash_difference_account_id
        cls.acc_fuel = find('5201')
        cls.acc_other_income = find('4109')
        cls.journal = cls.company.mc_cash_journal_id
        cls.acc_cash = cls.journal.default_account_id

    # ------------------------------------------------------------------ makers
    @classmethod
    def _make_territory(cls, code, user, date_from=None):
        territory = cls.env['mc.territory'].create({
            'name': 'Territory %s' % code, 'code': code, 'region_id': cls.region.id})
        cls.env['mc.territory.assignment'].create({
            'territory_id': territory.id, 'user_id': user.id,
            'date_from': date_from or cls.start - timedelta(days=30)})
        return territory

    @classmethod
    def _member_vals(cls, territory=None, **kw):
        n = next(_seq)
        vals = {
            'name': 'Member %s' % n, 'is_mc_member': True, 'mc_code': 'M%05d' % n,
            'nid_no': '%010d' % (1000000000 + n), 'father_name': 'Father', 'mother_name': 'Mother',
            'mobile': '0171%07d' % n, 'mc_territory_id': (territory or cls.territory).id,
            'street': 'Village', 'city': 'Dhaka',
            'mc_nominee_ids': [Command.create({'name': 'Nominee', 'relation': 'Wife', 'percent': 100.0})],
        }
        vals.update(kw)
        return vals

    @classmethod
    def _make_member(cls, territory=None, **kw):
        return cls.env['res.partner'].create(cls._member_vals(territory, **kw))

    @classmethod
    def _make_account(cls, territory=None, **kw):
        partner = cls._make_member(territory)
        return cls.env['mc.account'].create({
            'name': 'AC%05d' % next(_seq), 'partner_id': partner.id,
            'account_type_id': cls.account_type.id, **kw})

    @classmethod
    def _contract_vals(cls, account, **kw):
        vals = {
            'account_id': account.id, 'type': 'loan', 'date': cls.start,
            'duration_type_id': cls.duration.id, 'collection_type_id': cls.collection_type.id,
            'interest_rate': 15.0, 'installment_count': 24, 'principal': 1000.0,
            'actual_installment_amount': 60.0, 'savings_interest_rate': 12.0,
            'first_collection_date': cls.start + timedelta(days=7),
        }
        vals.update(kw)
        return vals

    @classmethod
    def _make_contract(cls, account=None, confirm=True, **kw):
        account = account or cls._make_account()
        contract = cls.env['mc.contract'].create(cls._contract_vals(account, **kw))
        if confirm:
            contract.action_confirm()
        return contract

    def _receipt(self, contract, date, installment=0.0, savings=0.0, post=True, **kw):
        receipt = self.env['mc.receipt'].create({
            'contract_id': contract.id, 'account_id': contract.account_id.id, 'date': date,
            'installment': installment, 'savings': savings, **kw})
        if post:
            receipt.action_post()
        return receipt

    # ----------------------------------------------------------------- helpers
    def _bal(self, account):
        """Posted balance (debit - credit) of a GL account."""
        groups = self.env['account.move.line']._read_group(
            [('account_id', '=', account.id), ('parent_state', '=', 'posted')], [], ['balance:sum'])
        return groups[0][0] or 0.0

    def _move_lines(self, move):
        """{account code: (debit, credit)} of a move (summed per account)."""
        res = {}
        for line in move.line_ids:
            d, c = res.get(line.account_id.code, (0.0, 0.0))
            res[line.account_id.code] = (d + line.debit, c + line.credit)
        return res

    def _plan(self, today=None):
        self.env['mc.planning']._run_for_company(self.company, today or self.today)

    def _savings(self, account):
        """Live savings balance (non-stored compute: drop the cache first)."""
        account.invalidate_recordset(['savings_balance', 'dps_balance'])
        return account.savings_balance

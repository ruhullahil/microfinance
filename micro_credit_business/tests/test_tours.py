from datetime import timedelta

from odoo import Command, fields
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'mc_tour')
class TestMcTours(HttpCase):
    """Browser tours. Test data is created here (not from demo): run on a database without demo data."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        demo = env['mc.demo']
        cls.company = env.company
        cls.company._mc_setup_accounting()
        # skip the 'Configure your document layout' wizard shown before the first print
        cls.company.external_report_layout_id = env.ref('web.external_layout_standard')
        masters = demo._demo_masters(cls.company)
        # tours must run any day of the week
        env['mc.holiday'].search([]).unlink()
        users = demo._demo_users()
        cls.territories = demo._demo_territories(cls.company, users)
        cls.members = demo._demo_members(cls.company, cls.territories, masters)
        cls.masters = masters
        today = fields.Date.context_today(env['mc.contract'])
        cls.today = today
        weekly = masters['weekly']
        pricing = masters['pricing']['weekly']

        def contract(member, type_, principal, actual, dps):
            return env['mc.contract'].create({
                'account_id': member.id, 'type': type_, 'date': today - timedelta(days=7),
                'duration_type_id': masters['duration'].id, 'collection_type_id': weekly.id,
                'principal': principal, 'interest_rate': pricing.interest_rate,
                'installment_count': pricing.installment_count,
                'actual_installment_amount': actual, 'dps_amount': dps,
                'collection_interval': 7, 'first_collection_date': today,
            })

        cls.sheet_contracts = (
            contract(cls.members[1], 'dps_and_loan', 2000, 150, 30)
            + contract(cls.members[2], 'dps_and_loan', 2000, 150, 30))
        cls.close_contract = contract(cls.members[3], 'loan', 1000, 60, 0)
        (cls.sheet_contracts + cls.close_contract).action_confirm()
        # a member without account for the "create account + loan" tour
        env['res.partner'].create({
            'name': "Tour Borrower", 'is_mc_member': True, 'mc_code': 'TB001', 'nid_no': '9876543210',
            'father_name': "F", 'mother_name': "M", 'mobile': '01799999999',
            'mc_territory_id': cls.territories[0].id, 'street': "S", 'city': "Dhaka",
            'mc_nominee_ids': [Command.create({'name': "N", 'relation': "Wife", 'percent': 100})],
        })
        env['mc.planning']._run_for_company(cls.company, today)
        cls.sheet = env['mc.collection.sheet'].search([
            ('date', '=', today), ('type', '=', 'dps_and_loan'), ('territory_id', '=', cls.territories[0].id)])

    def test_01_member(self):
        self.start_tour('/odoo/action-micro_credit_business.action_mc_member/new', 'mc_tour_member', login='admin')

    def test_02_account_and_loan(self):
        self.start_tour('/odoo/action-micro_credit_business.action_mc_account/new', 'mc_tour_account_loan', login='admin')
        self.assertTrue(self.env['mc.account'].search([('name', '=', 'TA-001')]))
        self.start_tour('/odoo/action-micro_credit_business.action_mc_contract/new', 'mc_tour_loan', login='admin')
        loan = self.env['mc.contract'].search([('account_id.name', '=', 'TA-001')])
        self.assertEqual((loan.state, loan.total_payable, loan.installment_amount, loan.savings_amount),
                         ('running', 1150.0, 47.0, 13.0))

    def test_03_sheet_keyboard_entry(self):
        self.assertTrue(self.sheet, "planning must have created today's sheet")
        self.start_tour('/odoo/action-micro_credit_business.action_mc_collection_sheet/%d' % self.sheet.id,
                        'mc_tour_sheet', login='admin')
        self.assertEqual(self.sheet.state, 'posted')
        self.assertEqual(self.sheet.total_collected, 300.0)

    def test_04_reports(self):
        self.start_tour('/odoo/action-micro_credit_business.action_mc_collection_sheet', 'mc_tour_reports',
                        login='admin')

    def test_05_change_manager(self):
        territory = self.territories[0]
        self.start_tour('/odoo/action-micro_credit_business.action_mc_territory/%d' % territory.id,
                        'mc_tour_change_manager', login='admin')
        self.assertEqual(territory.manager_id.login, 'collector2')

    def test_06_close_loan(self):
        self.start_tour('/odoo/action-micro_credit_business.action_mc_contract/%d' % self.close_contract.id,
                        'mc_tour_close_loan', login='admin')
        self.assertEqual(self.close_contract.state, 'closed')

    def test_07_collector_scope(self):
        self.start_tour('/odoo/action-micro_credit_business.action_mc_account', 'mc_tour_collector_scope',
                        login='collector1')

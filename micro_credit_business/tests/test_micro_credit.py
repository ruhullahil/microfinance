from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import McCommon


@tagged('post_install', '-at_install', 'mc_int')
class TestMember(McCommon):

    def test_nid_validation(self):
        for bad in ('123456789', '12345678901', 'ABCDEFGHIJ', '123456789012345678'):
            with self.subTest(nid=bad), self.assertRaises(ValidationError), self.cr.savepoint():
                self._make_member(nid_no=bad)
        for good in ('1234567890', '1234567890123', '12345678901234567'):
            self._make_member(nid_no=good)

    @mute_logger('odoo.sql_db')
    def test_nid_unique(self):
        self._make_member(nid_no='5555555555')
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self._make_member(nid_no='5555555555')

    def test_mobile_normalisation_and_format(self):
        self.assertEqual(self._make_member(mobile='+8801799999999').mobile, '01799999999')
        self.assertEqual(self._make_member(mobile='+880 1799-999998').mobile, '01799999998')
        self.assertEqual(self._make_member(mobile='1799999997').mobile, '01799999997')
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._make_member(mobile='0121234567')
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._make_member(mobile='12345')

    def test_required_fields_only_for_members(self):
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.env['res.partner'].create({'name': 'Incomplete', 'is_mc_member': True})
        # a plain contact needs nothing
        self.env['res.partner'].create({'name': 'Plain contact'})

    def test_nominee_total_must_be_100(self):
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._make_member(mc_nominee_ids=[
                Command.create({'name': 'A', 'relation': 'Son', 'percent': 60}),
                Command.create({'name': 'B', 'relation': 'Son', 'percent': 30})])
        self._make_member(mc_nominee_ids=[
            Command.create({'name': 'A', 'relation': 'Son', 'percent': 60}),
            Command.create({'name': 'B', 'relation': 'Son', 'percent': 40})])
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._make_member(mc_nominee_ids=[])

    def test_vendor_unaffected(self):
        vendor = self.env['res.partner'].create({
            'name': 'Vendor', 'mobile': 'not a number', 'supplier_rank': 1})
        self.assertFalse(vendor.is_mc_member)
        self.assertEqual(vendor.mobile, 'not a number')
        vendor.write({'nid_no': 'xx'})


@tagged('post_install', '-at_install', 'mc_int')
class TestTerritory(McCommon):

    def test_unlink_used_territory_blocked(self):
        self._make_member()
        with self.assertRaises(UserError):
            self.territory.unlink()

    def test_unlink_unused_territory_allowed(self):
        territory = self._make_territory('T-X', self.user_a)
        territory.unlink()
        self.assertFalse(territory.exists())

    def test_archive_rules(self):
        account = self._make_account()
        with self.assertRaises(UserError):
            self.territory.action_archive()  # active members
        empty = self._make_territory('T-E', self.user_a)
        empty.action_archive()
        self.assertFalse(empty.active)
        # region with an active territory cannot be archived
        with self.assertRaises(UserError):
            self.region.action_archive()
        # running contract blocks archive even without members flag being the cause
        self._make_contract(account)
        with self.assertRaises(UserError):
            self.territory.action_archive()

    def test_assignment_overlap_refused(self):
        with self.assertRaises((ValidationError, IntegrityError)), self.cr.savepoint(), mute_logger('odoo.sql_db'):
            self.env['mc.territory.assignment'].create({
                'territory_id': self.territory.id, 'user_id': self.user_b.id,
                'date_from': self.start - timedelta(days=30)})

    def test_collector_on_by_date(self):
        d1 = self.start + timedelta(days=50)
        self.env['mc.territory.assignment'].create({
            'territory_id': self.territory.id, 'user_id': self.user_b.id, 'date_from': d1})
        self.assertEqual(self.territory._collector_on(d1 - timedelta(days=1)), self.user_a)
        self.assertEqual(self.territory._collector_on(d1), self.user_b)
        self.assertEqual(self.territory._collector_on(self.today), self.user_b)
        self.assertEqual(self.territory.manager_id, self.user_b)
        first = self.territory.assignment_ids.sorted('date_from')[0]
        self.assertEqual(first.date_to, d1 - timedelta(days=1))
        self.assertFalse(self.territory._collector_on(self.start - timedelta(days=100)))

    def _setup_two_due_dates(self):
        self.company.mc_lookahead_days = 10
        self.d1 = self.today + timedelta(days=1)
        self.d2 = self.today + timedelta(days=8)
        self.contract = self._make_contract(
            date=self.today, first_collection_date=self.d1)
        self._plan()
        Sheet = self.env['mc.collection.sheet']
        self.sheet1 = Sheet.search([('date', '=', self.d1), ('territory_id', '=', self.territory.id)])
        self.sheet2 = Sheet.search([('date', '=', self.d2), ('territory_id', '=', self.territory.id)])
        self.assertTrue(self.sheet1 and self.sheet2)

    def test_change_manager_wizard(self):
        self._setup_two_due_dates()
        due = self.env['mc.due.line']
        due1 = due.search([('contract_id', '=', self.contract.id), ('due_date', '=', self.d1)])
        due2 = due.search([('contract_id', '=', self.contract.id), ('due_date', '=', self.d2)])
        self.assertEqual(due1.collector_id, self.user_a)
        # post the first sheet
        self.sheet1.action_fill_expected()
        self.sheet1.action_post()
        self.assertEqual(due1.state, 'paid')
        # effective date on/before the last posted sheet is refused
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self.env['mc.change.manager'].create({
                'territory_id': self.territory.id, 'user_id': self.user_b.id, 'date': self.d1,
            }).action_apply()
        wizard = self.env['mc.change.manager'].create({
            'territory_id': self.territory.id, 'user_id': self.user_b.id, 'date': self.d2,
            'reason': 'transfer'})
        self.assertEqual(wizard.due_line_count, 1)
        self.assertEqual(wizard.sheet_line_count, 1)
        wizard.action_apply()
        self.assertEqual(self.territory._collector_on(self.d2 - timedelta(days=1)), self.user_a)
        self.assertEqual(self.territory._collector_on(self.d2), self.user_b)
        # earlier / posted documents unchanged
        self.assertEqual(due1.collector_id, self.user_a)
        self.assertEqual(self.sheet1.collector_id, self.user_a)
        self.assertEqual(self.sheet1.state, 'posted')
        self.assertEqual(self.sheet1.line_ids.receipt_id.collector_id, self.user_a)
        # unpaid due line and draft sheet line moved
        self.assertEqual(due2.collector_id, self.user_b)
        self.assertFalse(self.sheet2.exists())
        new_sheet = self.env['mc.collection.sheet'].search([('date', '=', self.d2), ('state', '=', 'draft')])
        self.assertEqual(new_sheet.collector_id, self.user_b)
        self.assertEqual(new_sheet.line_ids.due_line_id, due2)


@tagged('post_install', '-at_install', 'mc_int')
class TestContract(McCommon):

    def test_pricing_onchange_and_amounts(self):
        contract = self.env['mc.contract'].new({
            'account_id': self._make_account().id, 'type': 'loan', 'principal': 1000.0,
            'duration_type_id': self.duration.id, 'collection_type_id': self.collection_type.id})
        contract._onchange_pricing()
        self.assertEqual(contract.interest_rate, 15.0)
        self.assertEqual(contract.installment_count, 24)
        self.assertEqual(contract.collection_interval, 7)
        self.assertEqual(contract.actual_installment_amount, 60.0)
        self.assertEqual(contract.total_payable, 1150.0)
        self.assertEqual(contract.installment_amount, 47.0)
        self.assertEqual(contract.savings_amount, 13.0)

    def test_confirm_entry(self):
        contract = self._make_contract()
        self.assertEqual(contract.state, 'running')
        self.assertEqual(contract.total_payable, 1150.0)
        self.assertEqual(contract.installment_amount, 47.0)
        self.assertEqual(contract.savings_amount, 13.0)
        move = contract.disbursement_move_id
        self.assertEqual(move.state, 'posted')
        self.assertEqual(move.mc_category, 'disbursement')
        lines = self._move_lines(move)
        self.assertEqual(lines[self.acc_receivable.code], (1150.0, 0.0))
        self.assertEqual(lines[self.acc_cash.code], (0.0, 1000.0))
        self.assertEqual(lines[self.acc_unearned.code], (0.0, 150.0))
        self.assertEqual(contract.remaining_amount, 1150.0)
        self.assertEqual(contract.interest_unearned, 150.0)
        self.assertEqual(contract.principal_remaining, 1000.0)
        # analytic stamp
        self.assertTrue(all(move.line_ids.mapped('analytic_distribution')))

    def test_one_open_loan_per_account(self):
        account = self._make_account()
        self._make_contract(account)
        with self.assertRaises(UserError):
            self._make_contract(account)


@tagged('post_install', '-at_install', 'mc_int')
class TestPlanning(McCommon):

    def setUp(self):
        super().setUp()
        self.company.mc_lookahead_days = 2

    def _dues(self, contract):
        return self.env['mc.due.line'].search([('contract_id', '=', contract.id)])

    def test_idempotent_and_lookahead(self):
        contract = self._make_contract(date=self.today, first_collection_date=self.today + timedelta(days=1))
        self._plan()
        dues = self._dues(contract)
        self.assertEqual(dues.mapped('due_date'), [self.today + timedelta(days=1)])
        line = dues
        self.assertEqual((line.exp_installment, line.exp_savings), (47.0, 13.0))
        sheets = self.env['mc.collection.sheet'].search([('territory_id', '=', self.territory.id)])
        self._plan()
        self._plan()
        self.assertEqual(self._dues(contract), dues)
        self.assertEqual(self.env['mc.collection.sheet'].search([('territory_id', '=', self.territory.id)]), sheets)
        self.assertEqual(sheets.line_ids.due_line_id, dues)
        self.assertEqual(contract.remaining_installment_count, 23)
        self.assertEqual(contract.next_collection_date, self.today + timedelta(days=8))

    def test_holiday_skip(self):
        day = self.today + timedelta(days=1)
        self.env['mc.holiday'].create({'name': 'Test holiday', 'date': day})
        contract = self._make_contract(date=self.today, first_collection_date=day)
        self._plan()
        self.assertFalse(self._dues(contract))
        # the skipped day does not consume an installment
        self.assertEqual(contract.remaining_installment_count, 24)
        self.assertEqual(contract.next_collection_date, day + timedelta(days=7))
        log = self.env['mc.planning.log'].search([('company_id', '=', self.company.id)], limit=1)
        self.assertEqual(log.holiday_skips, 1)

    def test_missed_not_carried(self):
        contract = self._make_contract(
            date=self.today - timedelta(days=5), first_collection_date=self.today - timedelta(days=3))
        self._plan()
        due = self._dues(contract)
        self.assertEqual(len(due), 1)
        self.assertEqual(due.state, 'marge')
        self.assertFalse(due.sheet_line_ids)
        self._plan()
        self.assertEqual(self._dues(contract), due)

    def test_installment_zero_after_payoff_savings_continue(self):
        contract = self._make_contract(date=self.today - timedelta(days=30),
                                       first_collection_date=self.today + timedelta(days=1))
        self._receipt(contract, self.today - timedelta(days=1), installment=1150.0)
        self.assertEqual(contract.remaining_amount, 0.0)
        self._plan()
        due = self._dues(contract)
        self.assertEqual(len(due), 1)
        self.assertEqual(due.exp_installment, 0.0)
        self.assertEqual(due.exp_savings, 13.0)

    def test_cleanup_after_close(self):
        contract = self._make_contract(date=self.today, first_collection_date=self.today + timedelta(days=1))
        self._plan()
        self.assertTrue(self._dues(contract))
        contract.state = 'closed'
        self._plan()
        self.assertFalse(self._dues(contract))
        self.assertFalse(self.env['mc.collection.sheet'].search([
            ('territory_id', '=', self.territory.id), ('state', '=', 'draft')]))
        log = self.env['mc.planning.log'].search([('company_id', '=', self.company.id)], limit=1)
        self.assertEqual(log.removed, 1)


@tagged('post_install', '-at_install', 'mc_int')
class TestPostingAndClosing(McCommon):

    def _week(self, contract, week):
        return self.start + timedelta(days=7 * week)

    def _pay_weeks(self, contract, upto):
        receipts = []
        for week in range(1, upto + 1):
            receipts.append(self._receipt(contract, self._week(contract, week), installment=47.0, savings=13.0))
        return receipts

    def test_b5_full_run(self):
        contract = self._make_contract()
        income_expected = {22: 34.0, 23: 47.0, 24: 47.0}
        for week in range(1, 26):
            receipt = self._receipt(contract, self._week(contract, week), installment=47.0, savings=13.0)
            with self.subTest(week=week):
                if week <= 24:
                    self.assertEqual(receipt.applied_installment, 47.0)
                    self.assertEqual(receipt.excess_to_savings, 0.0)
                    self.assertEqual(receipt.interest_recognised, income_expected.get(week, 0.0))
                    self.assertEqual(contract.remaining_amount, 1150.0 - 47.0 * week)
                else:
                    self.assertEqual(receipt.applied_installment, 22.0)
                    self.assertEqual(receipt.excess_to_savings, 25.0)
                    self.assertEqual(receipt.interest_recognised, 22.0)
                    lines = self._move_lines(receipt.move_id)
                    self.assertEqual(lines[self.acc_savings.code], (0.0, 38.0))
                    self.assertEqual(lines[self.acc_receivable.code], (0.0, 22.0))
                    self.assertEqual(lines[self.acc_unearned.code], (22.0, 0.0))
                    self.assertEqual(lines[self.acc_income.code], (0.0, 22.0))
            if week == 21:
                self.assertEqual(-self._bal(self.acc_income), 0.0)
        self.assertEqual(contract.remaining_amount, 0.0)
        self.assertEqual(contract.interest_recognised, 150.0)
        self.assertEqual(contract.principal_remaining, 0.0)
        self.assertEqual(contract.interest_unearned, 0.0)
        self.assertEqual(contract.excess_to_savings_total, 25.0)
        self.assertEqual(-self._bal(self.acc_income), 150.0)
        self.assertEqual(self._bal(self.acc_unearned), 0.0)
        self.assertEqual(self._bal(self.acc_receivable), 0.0)
        self.assertEqual(self._savings(contract.account_id), 13.0 * 25 + 25.0)
        # cash: -1000 disbursed + 25 receipts of 60 + ... installment 47*25 + 13*25
        self.assertEqual(self._bal(self.acc_cash), -1000.0 + 47.0 * 25 + 13.0 * 25)

    def test_receipt_cancel_restores_residual(self):
        contract = self._make_contract()
        r1 = self._receipt(contract, self._week(contract, 1), installment=47.0, savings=13.0)
        self.assertEqual(contract.remaining_amount, 1103.0)
        savings = self._savings(contract.account_id)
        r1.action_cancel()
        self.assertEqual(r1.state, 'cancel')
        self.assertEqual(contract.remaining_amount, 1150.0)
        self.assertEqual(contract.interest_recognised, 0.0)
        self.assertEqual(self._savings(contract.account_id), savings - 13.0)
        self.assertEqual(self._bal(self.acc_receivable), 1150.0)

    def test_sheet_post_and_reset(self):
        self.company.mc_lookahead_days = 2
        day = self.today + timedelta(days=1)
        contract = self._make_contract(date=self.today, first_collection_date=day)
        self._plan()
        sheet = self.env['mc.collection.sheet'].search([('date', '=', day), ('territory_id', '=', self.territory.id)])
        self.assertEqual(sheet.state, 'draft')
        self.assertEqual(sheet.total_expected, 60.0)
        sheet.action_fill_expected()
        sheet.action_post()
        self.assertEqual(sheet.state, 'posted')
        line = sheet.line_ids
        self.assertEqual(line.receipt_id.state, 'posted')
        self.assertEqual(line.receipt_id.sheet_id, sheet)
        self.assertEqual(line.due_line_id.state, 'paid')
        self.assertEqual(contract.remaining_amount, 1103.0)
        self.assertEqual(line.receipt_id.move_id.mc_sheet_id, sheet)
        sheet.action_reset()
        self.assertEqual(sheet.state, 'draft')
        self.assertFalse(line.receipt_id)
        self.assertEqual(line.due_line_id.state, 'not_mature')
        self.assertEqual(contract.remaining_amount, 1150.0)

    def test_withdrawal_limit_and_reversal(self):
        contract = self._make_contract()
        account = contract.account_id
        self._receipt(contract, self._week(contract, 1), savings=100.0)
        self.assertEqual(self._savings(account), 100.0)
        Withdrawal = self.env['mc.withdrawal']
        too_much = Withdrawal.create({'account_id': account.id, 'amount': 150.0, 'date': self.today})
        with self.assertRaises(UserError):
            too_much.action_post()
        ok = Withdrawal.create({'account_id': account.id, 'amount': 40.0, 'date': self.today})
        ok.action_post()
        self.assertEqual(ok.state, 'posted')
        self.assertEqual(self._savings(account), 60.0)
        self.assertEqual(ok.move_id.mc_category, 'withdraw_savings')
        # the limit uses the live balance even inside one transaction: 60 left, 70 refused
        again = Withdrawal.create({'account_id': account.id, 'amount': 70.0, 'date': self.today})
        with self.assertRaises(UserError):
            again.action_post()
        ok.action_cancel()
        self.assertEqual(ok.state, 'cancel')
        self.assertEqual(self._savings(account), 100.0)

    def _close(self, contract, option, reason='because'):
        wizard = self.env['mc.contract.close'].create({
            'contract_id': contract.id, 'option': option, 'reason': reason, 'date': self.today})
        wizard.action_close()
        return contract.close_move_id

    def test_close_waive(self):
        contract = self._make_contract()
        self._pay_weeks(contract, 22)
        self.assertEqual(contract.remaining_amount, 116.0)
        self.assertEqual(contract.principal_remaining, 0.0)
        with self.assertRaises(UserError):
            self._close(contract, 'waive', reason='')
        move = self._close(contract, 'waive')
        lines = self._move_lines(move)
        self.assertEqual(lines[self.acc_unearned.code], (116.0, 0.0))
        self.assertEqual(lines[self.acc_receivable.code], (0.0, 116.0))
        self.assertEqual(contract.state, 'closed')
        self.assertEqual(contract.close_option, 'waive')
        self.assertEqual(contract.remaining_amount, 0.0)

    def test_close_waive_refused_with_principal_left(self):
        contract = self._make_contract()
        self._pay_weeks(contract, 5)
        with self.assertRaises(UserError):
            self._close(contract, 'waive')

    def test_close_writeoff_week_15(self):
        contract = self._make_contract()
        self._pay_weeks(contract, 15)
        self.assertEqual(contract.remaining_amount, 445.0)
        self.assertEqual(contract.interest_unearned, 150.0)
        self.assertEqual(contract.principal_remaining, 295.0)
        move = self._close(contract, 'writeoff')
        self.assertEqual(move.mc_category, 'writeoff')
        lines = self._move_lines(move)
        self.assertEqual(lines[self.acc_unearned.code], (150.0, 0.0))
        self.assertEqual(lines[self.acc_loss.code], (295.0, 0.0))
        self.assertEqual(lines[self.acc_receivable.code], (0.0, 445.0))
        self.assertEqual(contract.state, 'closed')
        self.assertEqual(contract.remaining_amount, 0.0)

    def test_close_savings_then_writeoff(self):
        contract = self._make_contract()
        self._pay_weeks(contract, 15)
        account = contract.account_id
        self.assertEqual(self._savings(account), 195.0)
        move = self._close(contract, 'savings_then_waive_or_writeoff')
        self.assertEqual(self._savings(account), 0.0)
        lines = self._move_lines(move)
        self.assertEqual(lines[self.acc_unearned.code], (150.0, 0.0))
        self.assertEqual(lines[self.acc_loss.code], (100.0, 0.0))
        self.assertEqual(lines[self.acc_receivable.code], (0.0, 250.0))
        self.assertEqual(contract.state, 'closed')
        self.assertEqual(contract.remaining_amount, 0.0)

    def test_close_paid_requires_zero_remaining(self):
        contract = self._make_contract()
        with self.assertRaises(UserError):
            self._close(contract, 'paid')
        self._receipt(contract, self._week(contract, 1), installment=1150.0)
        self._close(contract, 'paid', reason='')
        self.assertEqual(contract.state, 'closed')


@tagged('post_install', '-at_install', 'mc_int')
class TestOtherPostings(McCommon):

    def test_savings_interest_run(self):
        contract = self._make_contract()
        account = contract.account_id
        date_from = self.start + timedelta(days=10)
        date_to = date_from + timedelta(days=29)
        self._receipt(contract, date_from, savings=1000.0)
        run = self.env['mc.savings.interest.run'].create({'date_from': date_from, 'date_to': date_to})
        run.action_compute()
        self.assertEqual(run.state, 'computed')
        line = run.line_ids.filtered(lambda l: l.account_id == account)
        self.assertEqual(len(line), 1)
        self.assertEqual(line.days, 30)
        self.assertEqual(line.balance, 1000.0)
        self.assertEqual(line.rate, 12.0)
        self.assertEqual(line.interest, round(1000.0 * 12 / 100 * 30 / 365, 2))
        run.action_post()
        self.assertEqual(run.state, 'posted')
        self.assertEqual(run.move_id.state, 'posted')
        self.assertEqual(self._savings(account), 1000.0 + line.interest)
        run.action_reverse()
        self.assertEqual(run.state, 'reversed')
        self.assertEqual(self._savings(account), 1000.0)

    def test_cash_handover_difference(self):
        contract = self._make_contract()
        self._receipt(contract, self.start + timedelta(days=7), savings=2000.0)
        office = self.env['account.journal'].create({
            'name': 'Head Office Cash', 'code': 'HOC', 'type': 'cash',
            'default_account_id': self.env['account.account'].create({
                'code': '1099', 'name': 'HO Cash', 'account_type': 'asset_cash',
                'company_ids': [Command.set([self.company.id])]}).id})
        cash_before = self._bal(self.acc_cash)
        handover = self.env['mc.cash.handover'].create({
            'territory_id': self.territory.id, 'date': self.today,
            'dest_journal_id': office.id, 'counted_amount': cash_before - 20.0})
        self.assertEqual(handover.expected_amount, cash_before)
        self.assertEqual(handover.difference, -20.0)
        handover.action_post()
        self.assertEqual(handover.state, 'posted')
        lines = self._move_lines(handover.move_id)
        self.assertEqual(lines[self.acc_diff.code], (20.0, 0.0))
        self.assertEqual(lines[self.acc_cash.code], (0.0, cash_before))
        self.assertEqual(lines[office.default_account_id.code], (cash_before - 20.0, 0.0))
        self.assertEqual(self._bal(self.acc_cash), 0.0)

    def test_entry_posting_with_entry_type(self):
        expense = self.env['mc.entry.type'].create({
            'name': 'Fuel', 'type': 'expense', 'account_id': self.acc_fuel.id, 'is_fuel_cost': True})
        income = self.env['mc.entry.type'].create({
            'name': 'Other income', 'type': 'income', 'account_id': self.acc_other_income.id,
            'is_other_income': True})
        Entry = self.env['mc.entry']
        e1 = Entry.create({'entry_type_id': expense.id, 'territory_id': self.territory.id,
                           'amount': 80.0, 'date': self.today})
        e1.action_post()
        self.assertEqual(e1.state, 'posted')
        self.assertEqual(e1.move_id.mc_category, 'entry')
        self.assertEqual(e1.move_id.mc_entry_type_id, expense)
        self.assertEqual(e1.collector_id, self.user_a)
        lines = self._move_lines(e1.move_id)
        self.assertEqual(lines[self.acc_fuel.code], (80.0, 0.0))
        self.assertEqual(lines[self.acc_cash.code], (0.0, 80.0))
        e2 = Entry.create({'entry_type_id': income.id, 'territory_id': self.territory.id,
                           'amount': 30.0, 'date': self.today})
        e2.action_post()
        lines = self._move_lines(e2.move_id)
        self.assertEqual(lines[self.acc_other_income.code], (0.0, 30.0))
        self.assertEqual(lines[self.acc_cash.code], (30.0, 0.0))
        e1.action_cancel()
        self.assertEqual(self._bal(self.acc_fuel), 0.0)


@tagged('post_install', '-at_install', 'mc_int')
class TestSecurityAndReports(McCommon):

    def test_collector_sees_only_own_territory(self):
        c_a = self._make_contract(self._make_account(self.territory))
        c_b = self._make_contract(self._make_account(self.territory_b))
        self.company.mc_lookahead_days = 2
        for contract in (c_a, c_b):
            contract.write({'first_collection_date': self.today + timedelta(days=1),
                            'next_collection_date': self.today + timedelta(days=1)})
        self._plan()
        for model, rec_a, rec_b in (
            ('mc.contract', c_a, c_b),
            ('mc.due.line', c_a.due_line_ids, c_b.due_line_ids),
            ('mc.collection.sheet', c_a.due_line_ids.sheet_line_ids.sheet_id,
             c_b.due_line_ids.sheet_line_ids.sheet_id),
        ):
            with self.subTest(model=model):
                self.assertTrue(rec_a and rec_b)
                seen = self.env[model].with_user(self.user_a).search([])
                self.assertIn(rec_a, seen)
                self.assertNotIn(rec_b, seen)
                seen_b = self.env[model].with_user(self.user_b).search([])
                self.assertIn(rec_b, seen_b)
                self.assertNotIn(rec_a, seen_b)
        with self.assertRaises(AccessError):
            c_b.with_user(self.user_a).read(['name'])

    def test_reports_and_cash_book_closing(self):
        contract = self._make_contract()
        account = contract.account_id
        for week in range(1, 4):
            self._receipt(contract, self.start + timedelta(days=7 * week), installment=47.0, savings=13.0)
        self.env['mc.withdrawal'].create({
            'account_id': account.id, 'amount': 20.0, 'date': self.start + timedelta(days=30)}).action_post()
        etype = self.env['mc.entry.type'].create({
            'name': 'Fuel', 'type': 'expense', 'account_id': self.acc_fuel.id})
        self.env['mc.entry'].create({
            'entry_type_id': etype.id, 'territory_id': self.territory.id, 'amount': 15.0,
            'date': self.start + timedelta(days=31)}).action_post()
        data = {
            'company_id': self.company.id,
            'date_from': fields.Date.to_string(self.start - timedelta(days=10)),
            'date_to': fields.Date.to_string(self.today),
            'region_ids': [], 'territory_ids': [], 'collector_ids': [],
        }
        for name in ('cash_book', 'income_expense', 'datewise_income_expense',
                     'collection_distribution', 'loan_distribution', 'saving_return'):
            with self.subTest(report=name):
                model = self.env['report.micro_credit_business.mc_%s_report' % name]
                values = model._get_report_values([], data=dict(data))
                self.assertIn('report_name', values)
        book = self.env['report.micro_credit_business.mc_cash_book_report']._get_report_values(
            [], data=dict(data))
        closing = book['datas'][-1]['balance'] if book['datas'] else book['opening']
        self.assertAlmostEqual(closing, self._bal(self.acc_cash), places=2)
        # with filters
        filtered = dict(data, territory_ids=[self.territory.id], region_ids=[self.region.id],
                        collector_ids=[self.user_a.id])
        for name in ('cash_book', 'income_expense', 'datewise_income_expense',
                     'collection_distribution', 'loan_distribution', 'saving_return'):
            with self.subTest(report=name, filtered=True):
                self.env['report.micro_credit_business.mc_%s_report' % name]._get_report_values(
                    [], data=dict(filtered))

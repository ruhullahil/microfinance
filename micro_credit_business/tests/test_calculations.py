from odoo.tests import BaseCase, tagged

from odoo.addons.micro_credit_business.lib import calculations as calc


@tagged('post_install', '-at_install', 'mc_unit')
class TestCalculations(BaseCase):

    # ------------------------------------------------------------------
    # total_payable / installment_floor / savings_per_visit
    # ------------------------------------------------------------------

    def test_total_payable(self):
        self.assertEqual(calc.total_payable(1000, 15), 1150)

    def test_installment_floor(self):
        self.assertEqual(calc.installment_floor(1150, 24), 47)

    def test_installment_floor_zero_count_returns_zero(self):
        # Real code guards against division by zero and returns 0.
        self.assertEqual(calc.installment_floor(1150, 0), 0)

    def test_savings_per_visit(self):
        self.assertEqual(calc.savings_per_visit(60, 47, 0), 13)

    def test_savings_per_visit_default_dps(self):
        self.assertEqual(calc.savings_per_visit(60, 47), 13)

    def test_negative_principal_keeps_sign(self):
        self.assertEqual(calc.total_payable(-1000, 15), -1150)

    # ------------------------------------------------------------------
    # apply_installment -> (applied_to_loan, excess_to_savings)
    # ------------------------------------------------------------------

    def test_apply_installment_normal(self):
        self.assertEqual(calc.apply_installment(47, 1103), (47, 0))

    def test_apply_installment_final_partial(self):
        self.assertEqual(calc.apply_installment(47, 22), (22, 25))

    def test_apply_installment_nothing_remaining(self):
        self.assertEqual(calc.apply_installment(47, 0), (0, 47))

    def test_apply_installment_negative_never_applied_to_loan(self):
        applied, excess = calc.apply_installment(-47, 100)
        self.assertEqual(applied, 0)
        self.assertEqual(excess, -47)

    # ------------------------------------------------------------------
    # interest_recognition, B.5 worked example (principal 1000, interest 150)
    # ------------------------------------------------------------------

    PRINCIPAL = 1000
    INTEREST = 150
    INSTALLMENT = 47

    def _recognition_for_week(self, week, applied_now):
        applied_before = (week - 1) * self.INSTALLMENT
        return calc.interest_recognition(
            applied_before, applied_now, self.PRINCIPAL, self.INTEREST)

    def test_interest_recognition_weeks_1_to_21_are_zero(self):
        for week in range(1, 22):
            with self.subTest(week=week):
                self.assertEqual(
                    self._recognition_for_week(week, self.INSTALLMENT), 0)

    def test_interest_recognition_week_22(self):
        self.assertEqual(self._recognition_for_week(22, 47), 34)

    def test_interest_recognition_week_23(self):
        self.assertEqual(self._recognition_for_week(23, 47), 47)

    def test_interest_recognition_week_24(self):
        self.assertEqual(self._recognition_for_week(24, 47), 47)

    def test_interest_recognition_week_25_applied_22(self):
        self.assertEqual(self._recognition_for_week(25, 22), 22)

    def test_interest_recognition_total_is_150(self):
        # Weeks 1..24 at 47 each, then week 25 applied 22.
        total = 0
        for week in range(1, 25):
            total += self._recognition_for_week(week, self.INSTALLMENT)
        total += self._recognition_for_week(25, 22)
        self.assertEqual(total, self.INTEREST)

    def test_interest_recognition_never_exceeds_interest(self):
        running = 0
        applied_so_far = 0
        for applied_now in [47] * 24 + [22, 0, 0]:
            running += calc.interest_recognition(
                applied_so_far, applied_now, self.PRINCIPAL, self.INTEREST)
            applied_so_far += applied_now
            self.assertLessEqual(running, self.INTEREST)
        self.assertEqual(running, self.INTEREST)

    # ------------------------------------------------------------------
    # writeoff_split -> (unearned_to_remove, principal_to_loan_loss)
    # ------------------------------------------------------------------

    def test_writeoff_split_example(self):
        self.assertEqual(calc.writeoff_split(445, 150), (150, 295))

    def test_writeoff_split_unearned_capped_at_receivable(self):
        self.assertEqual(calc.writeoff_split(100, 150), (100, 0))

    def test_writeoff_split_zero_unearned(self):
        self.assertEqual(calc.writeoff_split(445, 0), (0, 445))

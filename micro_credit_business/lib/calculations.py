"""Pure calculation helpers (no database, unit-testable)."""


def total_payable(principal, interest_rate):
    """principal x (1 + rate%)."""
    return round(principal * (1.0 + interest_rate / 100.0), 2)


def installment_floor(total, count):
    """Installment rounded DOWN to whole taka."""
    if not count:
        return 0
    return int(total / count)


def savings_per_visit(actual, installment, dps=0):
    return actual - installment - dps


def apply_installment(installment, remaining):
    """Return (applied_to_loan, excess_to_savings) for an entered installment."""
    applied = max(0, min(installment, remaining))
    return applied, installment - applied


def _recognised(applied, principal, interest):
    return min(interest, max(0, applied - principal))


def interest_recognition(applied_before, applied_now, principal, interest):
    """Interest recognised by this receipt (principal first, BR-16)."""
    return (_recognised(applied_before + applied_now, principal, interest)
            - _recognised(applied_before, principal, interest))


def writeoff_split(receivable_remaining, unearned_remaining):
    """Return (unearned_to_remove, principal_to_loan_loss)."""
    unearned = min(unearned_remaining, receivable_remaining)
    return unearned, receivable_remaining - unearned

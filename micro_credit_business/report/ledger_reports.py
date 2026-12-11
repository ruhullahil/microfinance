# -*- coding: utf-8 -*-
"""Ledger-based reports (BR-20).

Every report model reads posted journal items (account.move.line) joined to
their journal entry (account.move) through ORM domains and `_read_group`.
The filter values come from the `mc.report.wizard` as a plain dict:
company_id, date_from, date_to, region_ids, territory_ids, collector_ids.
Loan and saving-return lists read mc.contract and mc.withdrawal instead.
"""
from collections import defaultdict
from datetime import timedelta

from odoo import api, fields, models

# Old "Particular" labels of the Daily Cash Book (BR-20).
CASH_PARTICULARS = {
    'savings': 'Deposit',
    'installment': 'Installment Of Loan',
    'dps': 'Installment Of DPS',
    'withdraw_dps': 'Withdraw Of DPS',
    'disbursement': 'Loan Given',
    'withdraw_savings': 'Deposit Withdraw',
}


def _mc_filters(env, data):
    data = data or {}
    return {
        'company': env['res.company'].browse(data.get('company_id') or env.company.id),
        'date_from': fields.Date.to_date(data.get('date_from')) or fields.Date.today(),
        'date_to': fields.Date.to_date(data.get('date_to')) or fields.Date.today(),
        'region_ids': data.get('region_ids') or [],
        'territory_ids': data.get('territory_ids') or [],
        'collector_ids': data.get('collector_ids') or [],
    }


def _mc_base_values(f, report_name):
    return {
        'report_name': report_name,
        'company_name': f['company'].name,
        'date_from': f['date_from'],
        'date_to': f['date_to'],
    }


def _mc_line_domain(f, *extra, start=None, end=None):
    """Posted journal items of the company, filtered by dates and MC dimensions."""
    domain = [
        ('company_id', '=', f['company'].id),
        ('parent_state', '=', 'posted'),
    ]
    if start:
        domain.append(('date', '>=', start))
    if end:
        domain.append(('date', '<=', end))
    if f['territory_ids']:
        domain.append(('move_id.mc_territory_id', 'in', f['territory_ids']))
    if f['collector_ids']:
        domain.append(('move_id.mc_collector_id', 'in', f['collector_ids']))
    if f['region_ids']:
        domain.append(('move_id.mc_territory_id.region_id', 'in', f['region_ids']))
    domain.extend(extra)
    return domain


def _mc_range(f):
    return {'start': f['date_from'], 'end': f['date_to']}


def _mc_opening_end(f):
    return f['date_from'] - timedelta(days=1)


def _mc_total(Line, domain):
    return Line._read_group(domain, aggregates=['balance:sum'])[0][0] or 0.0


def _mc_move_balances(Line, domain):
    """[(account.move, balance)] for matching lines, one entry per journal entry."""
    return [
        (move, balance or 0.0)
        for move, balance in Line._read_group(domain, groupby=['move_id'], aggregates=['balance:sum'])
    ]


def _mc_day_balances(Line, domain):
    """{date: balance} for matching lines, grouped by accounting date."""
    return {
        day: balance or 0.0
        for day, balance in Line._read_group(domain, groupby=['date:day'], aggregates=['balance:sum'])
    }


def _mc_cash_journals(env, f):
    """Territory cash journals when a territory/region filter is set, else company + all territories."""
    company = f['company']
    Territory = env['mc.territory'].with_context(active_test=False)
    domain = [('company_id', '=', company.id)]
    if f['territory_ids']:
        domain.append(('id', 'in', f['territory_ids']))
    if f['region_ids']:
        domain.append(('region_id', 'in', f['region_ids']))
    territories = Territory.search(domain)
    if f['territory_ids'] or f['region_ids']:
        return territories.mapped('cash_journal_id')
    return company.mc_cash_journal_id | territories.mapped('cash_journal_id')


def _mc_particular(move):
    if move.mc_category == 'entry':
        return move.ref or 'Entry'
    return CASH_PARTICULARS.get(move.mc_category, move.mc_category or '')


def _mc_bucket(Line, f, account, categories):
    """{(date, mc_category): balance} for one account and the given categories."""
    buckets = defaultdict(float)
    if not account:
        return buckets
    domain = _mc_line_domain(
        f,
        ('account_id', '=', account.id),
        ('move_id.mc_category', 'in', categories),
        **_mc_range(f),
    )
    for move, balance in _mc_move_balances(Line, domain):
        buckets[(move.date, move.mc_category)] += balance
    return buckets


def _mc_address(partner):
    return ', '.join(part for part in (partner.street, partner.street2, partner.city) if part)


def _mc_doc_domain(f, extra):
    """Domain for mc.contract / mc.withdrawal (mixin fields, stored)."""
    domain = [
        ('company_id', '=', f['company'].id),
        ('date', '>=', f['date_from']),
        ('date', '<=', f['date_to']),
    ] + extra
    if f['territory_ids']:
        domain.append(('territory_id', 'in', f['territory_ids']))
    if f['collector_ids']:
        domain.append(('collector_id', 'in', f['collector_ids']))
    if f['region_ids']:
        domain.append(('region_id', 'in', f['region_ids']))
    return domain


class McCashBookReport(models.AbstractModel):
    _name = 'report.micro_credit_business.mc_cash_book_report'
    _description = 'MC Daily Cash Book'

    @api.model
    def _get_report_values(self, docids, data=None):
        f = _mc_filters(self.env, data)
        Line = self.env['account.move.line'].with_context(active_test=False)
        accounts = _mc_cash_journals(self.env, f).mapped('default_account_id')
        opening = _mc_total(
            Line, _mc_line_domain(f, ('account_id', 'in', accounts.ids), end=_mc_opening_end(f))
        )
        grouped = defaultdict(float)
        for move, balance in _mc_move_balances(
            Line, _mc_line_domain(f, ('account_id', 'in', accounts.ids), **_mc_range(f))
        ):
            grouped[(move.date, _mc_particular(move))] += balance
        datas = []
        running = opening
        for day, particular in sorted(grouped):
            amount = grouped[(day, particular)]
            running += amount
            datas.append({'date': day, 'particular': particular, 'amount': amount, 'balance': running})
        values = _mc_base_values(f, 'DAILY CASH BOOK REPORT')
        values.update({'opening': opening, 'datas': datas})
        return values


class McIncomeExpenseReport(models.AbstractModel):
    _name = 'report.micro_credit_business.mc_income_expense_report'
    _description = 'MC Income vs Expense'

    @api.model
    def _get_report_values(self, docids, data=None):
        f = _mc_filters(self.env, data)
        company = f['company']
        Line = self.env['account.move.line'].with_context(active_test=False)
        income = company.mc_interest_income_account_id | company.mc_penalty_income_account_id | company.mc_recovery_income_account_id
        expense = company.mc_savings_interest_expense_account_id | company.mc_loan_loss_account_id
        both = income | expense
        # Income is a credit (negative balance), so the net effect is -balance on both sides.
        opening = -_mc_total(Line, _mc_line_domain(f, ('account_id', 'in', both.ids), end=_mc_opening_end(f)))
        income_by_day = _mc_day_balances(Line, _mc_line_domain(f, ('account_id', 'in', income.ids), **_mc_range(f)))
        expense_by_day = _mc_day_balances(Line, _mc_line_domain(f, ('account_id', 'in', expense.ids), **_mc_range(f)))
        datas = []
        running = opening
        for day in sorted(set(income_by_day) | set(expense_by_day)):
            income_amount = -income_by_day.get(day, 0.0)
            expense_amount = expense_by_day.get(day, 0.0)
            running += income_amount - expense_amount
            datas.append({'date': day, 'income': income_amount, 'expense': expense_amount, 'balance': running})
        values = _mc_base_values(f, 'INCOME VS EXPENSE REPORT')
        values.update({'opening': opening, 'datas': datas})
        return values


class McDatewiseIncomeExpenseReport(models.AbstractModel):
    _name = 'report.micro_credit_business.mc_datewise_income_expense_report'
    _description = 'MC Date-wise Income and Expense'

    @api.model
    def _get_report_values(self, docids, data=None):
        f = _mc_filters(self.env, data)
        company = f['company']
        Line = self.env['account.move.line'].with_context(active_test=False)
        cash_accounts = _mc_cash_journals(self.env, f).mapped('default_account_id')
        service = _mc_day_balances(Line, _mc_line_domain(
            f, ('account_id', 'in', company.mc_interest_income_account_id.ids), **_mc_range(f)))
        # mc.entry moves are counted separately below (by sign), never twice.
        not_entry = ('move_id.mc_category', '!=', 'entry')
        other_income = _mc_day_balances(Line, _mc_line_domain(
            f, ('account_id', 'in', (company.mc_penalty_income_account_id | company.mc_recovery_income_account_id).ids),
            not_entry, **_mc_range(f)))
        other_expense = _mc_day_balances(Line, _mc_line_domain(
            f, ('account_id', 'in', (company.mc_savings_interest_expense_account_id | company.mc_loan_loss_account_id).ids),
            not_entry, **_mc_range(f)))
        # Entry (mc.entry) lines on non-cash accounts: credit = income, debit = expense.
        entry_base = [
            ('move_id.mc_category', '=', 'entry'),
            ('account_id', 'not in', cash_accounts.ids),
        ]
        entry_income = _mc_day_balances(Line, _mc_line_domain(f, *entry_base, ('balance', '<', 0), **_mc_range(f)))
        entry_expense = _mc_day_balances(Line, _mc_line_domain(f, *entry_base, ('balance', '>', 0), **_mc_range(f)))
        # Entry-type flags classify entry expenses into Fuel / Salary / Other columns.
        fuel_by_day, salary_by_day = {}, {}
        EntryType = self.env['mc.entry.type'].with_context(active_test=False)
        for flag, bucket in (('is_fuel_cost', fuel_by_day), ('is_salary_cost', salary_by_day)):
            types = EntryType.search([('company_id', '=', company.id), (flag, '=', True)])
            if types:
                bucket.update(_mc_day_balances(Line, _mc_line_domain(
                    f, *entry_base, ('balance', '>', 0), ('move_id.mc_entry_type_id', 'in', types.ids),
                    **_mc_range(f))))
        days = set(service) | set(other_income) | set(other_expense) | set(entry_income) | set(entry_expense)
        datas = []
        for day in sorted(days):
            service_amount = -service.get(day, 0.0)
            others_income = -other_income.get(day, 0.0) - entry_income.get(day, 0.0)
            fuel = fuel_by_day.get(day, 0.0)
            salary = salary_by_day.get(day, 0.0)
            others_expense = other_expense.get(day, 0.0) + entry_expense.get(day, 0.0) - fuel - salary
            datas.append({
                'date': day,
                'service': service_amount,
                'others_income': others_income,
                'income_total': service_amount + others_income,
                'fuel': fuel,
                'salary': salary,
                'others_expense': others_expense,
                'expense_total': fuel + salary + others_expense,
            })
        values = _mc_base_values(f, 'DATE WISE INCOME AND EXPENSE REPORT')
        values.update({'datas': datas})
        return values


class McCollectionDistributionReport(models.AbstractModel):
    _name = 'report.micro_credit_business.mc_collection_distribution_report'
    _description = 'MC Date-wise Collection and Distribution'

    @api.model
    def _get_report_values(self, docids, data=None):
        f = _mc_filters(self.env, data)
        company = f['company']
        Line = self.env['account.move.line'].with_context(active_test=False)
        savings = _mc_bucket(Line, f, company.mc_savings_account_id, ['savings', 'withdraw_savings'])
        loan = _mc_bucket(Line, f, company.mc_receivable_account_id, ['installment', 'disbursement'])
        dps = _mc_bucket(Line, f, company.mc_dps_account_id, ['dps', 'withdraw_dps'])
        days = sorted({key[0] for bucket in (savings, loan, dps) for key in bucket})
        datas = []
        for day in days:
            deposit = -savings.get((day, 'savings'), 0.0)
            deposit_withdraw = savings.get((day, 'withdraw_savings'), 0.0)
            loan_collection = -loan.get((day, 'installment'), 0.0)
            loan_distribution = loan.get((day, 'disbursement'), 0.0)
            dps_collection = -dps.get((day, 'dps'), 0.0)
            dps_withdraw = dps.get((day, 'withdraw_dps'), 0.0)
            datas.append({
                'date': day,
                'deposit': deposit,
                'deposit_withdraw': deposit_withdraw,
                'deposit_net': deposit - deposit_withdraw,
                'loan_collection': loan_collection,
                'loan_distribution': loan_distribution,
                'loan_net': loan_collection - loan_distribution,
                'dps_collection': dps_collection,
                'dps_withdraw': dps_withdraw,
                'dps_net': dps_collection - dps_withdraw,
            })
        values = _mc_base_values(f, 'DATE WISE COLLECTION AND DISTRIBUTION')
        values.update({'datas': datas})
        return values


class McLoanDistributionReport(models.AbstractModel):
    _name = 'report.micro_credit_business.mc_loan_distribution_report'
    _description = 'MC Loan Distribution List'

    @api.model
    def _get_report_values(self, docids, data=None):
        f = _mc_filters(self.env, data)
        Contract = self.env['mc.contract'].with_context(active_test=False)
        contracts = Contract.search(
            _mc_doc_domain(f, [('state', 'in', ['running', 'closed'])]), order='date, id'
        )
        datas = []
        for contract in contracts:
            partner = contract.partner_id
            datas.append({
                'date': contract.date,
                'name': partner.name,
                'mobile': partner.mobile or '',
                'father': partner.father_name or '',
                'address': _mc_address(partner),
                'member_no': contract.account_id.name,
                'loan_type': contract.collection_type_id.name or '',
                'installments': contract.installment_count,
                'loan_amount': contract.principal,
                'collectable': contract.total_payable,
                'remain': contract.remaining_amount,
            })
        values = _mc_base_values(f, 'LOAN DISTRIBUTION LIST')
        values.update({
            'datas': datas,
            'total_loan': sum(d['loan_amount'] for d in datas),
            'total_collectable': sum(d['collectable'] for d in datas),
            'total_remain': sum(d['remain'] for d in datas),
        })
        return values


class McSavingReturnReport(models.AbstractModel):
    _name = 'report.micro_credit_business.mc_saving_return_report'
    _description = 'MC Saving Return List'

    @api.model
    def _get_report_values(self, docids, data=None):
        f = _mc_filters(self.env, data)
        Withdrawal = self.env['mc.withdrawal'].with_context(active_test=False)
        withdrawals = Withdrawal.search(_mc_doc_domain(f, [('state', '=', 'posted')]), order='date, id')
        datas = []
        for withdrawal in withdrawals:
            account = withdrawal.account_id
            partner = account.partner_id
            datas.append({
                'date': withdrawal.date,
                'name': partner.name,
                'mobile': partner.mobile or '',
                'father': partner.father_name or '',
                'address': _mc_address(partner),
                'member_no': account.name,
                'savings': account.savings_balance,
                'withdrawn': withdrawal.amount,
                'loan': account.current_loan_id.remaining_amount if account.current_loan_id else 0.0,
                'manager': withdrawal.territory_id.manager_id.name or '',
            })
        values = _mc_base_values(f, 'SAVING RETURN LIST')
        values.update({
            'datas': datas,
            'total_withdrawn': sum(d['withdrawn'] for d in datas),
        })
        return values

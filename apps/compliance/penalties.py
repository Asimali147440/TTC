"""
Penalty ESTIMATES for late tax payments and late Corporate Tax returns.

Rules used (check the FTA's latest position before advising a client):
- Late payment of Corporate Tax (Cabinet Decision No. 75 of 2023) and of VAT from 14 April 2026
  (Cabinet Decision No. 129 of 2025): a monthly penalty at 14% per annum on the unpaid tax, for
  each month or part of a month, from the day after the due date. Not compounded.
- Late Corporate Tax return: AED 500 for each month or part of a month for the first 12 months,
  then AED 1,000 a month.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings

from apps.core.utils import add_months, money

ZERO = Decimal("0.00")


def months_or_part(due_date, today):
    """Number of monthly periods (or parts) that have begun since the day after the due date."""
    if not due_date or today <= due_date:
        return 0
    start = due_date + timedelta(days=1)
    count = 0
    boundary = start
    while boundary <= today and count < 600:
        count += 1
        boundary = add_months(start, count)
    return count


def late_payment_penalty(unpaid, due_date, today):
    if not unpaid or unpaid <= 0:
        return ZERO, 0
    months = months_or_part(due_date, today)
    monthly = settings.LATE_PAYMENT_ANNUAL_RATE / 12
    return money(Decimal(unpaid) * monthly * months), months


def ct_late_filing_penalty(due_date, today):
    months = months_or_part(due_date, today)
    first, later = settings.CT_LATE_FILING_MONTHLY_AED
    return money(first * min(months, 12) + later * max(months - 12, 0)), months


def estimate_for_vat(vat_return, today):
    """(amount, explanation) for an unfiled or unpaid VAT return past its due date."""
    if vat_return.is_filed or not vat_return.due_date or today <= vat_return.due_date:
        return ZERO, ""
    amount, months = late_payment_penalty(vat_return.net_vat_due_aed, vat_return.due_date, today)
    if amount <= 0:
        return ZERO, "Past the due date (no VAT payable, so no late-payment penalty)."
    note = (f"Late payment: 14% a year on AED {vat_return.net_vat_due_aed:,.2f} for {months} month(s) or part. "
            "A separate late-filing penalty can also apply and is not included.")
    if vat_return.due_date < settings.VAT_LATE_PAYMENT_REGIME_FROM:
        note += " Due before 14 April 2026, when the earlier penalty rules applied; the real figure may differ."
    return amount, note


def estimate_for_ct(filing, today):
    if filing.is_filed or not filing.statutory_due_date or today <= filing.statutory_due_date:
        return ZERO, ""
    filing_penalty, months = ct_late_filing_penalty(filing.statutory_due_date, today)
    payment_penalty, _ = late_payment_penalty(filing.tax_liability_aed, filing.statutory_due_date, today)
    note = (f"Late return: AED {filing_penalty:,.2f} ({months} month(s) or part). "
            f"Late payment: AED {payment_penalty:,.2f} (14% a year on AED {filing.tax_liability_aed:,.2f}).")
    return filing_penalty + payment_penalty, note

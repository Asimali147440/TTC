"""
UAE Corporate Tax computation (Federal Decree-Law No. 47 of 2022).

Pure functions so the rules can be unit-tested and reviewed in one place.
This is a computation aid: every return must be reviewed by a qualified tax
professional before filing.
"""
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings

from apps.core.utils import money

ZERO = Decimal("0.00")


@dataclass
class CTInputs:
    period_start: object
    period_end: object
    accounting_net_profit: Decimal
    exempt_income: Decimal = ZERO
    non_deductible_expenses: Decimal = ZERO
    total_revenue: Decimal = ZERO
    sbr_elected: bool = False
    qfzp: bool = False
    qfzp_non_qualifying_revenue: Decimal = ZERO
    qfzp_non_qualifying_income: Decimal = ZERO
    losses_brought_forward: Decimal = ZERO
    prior_period_revenues: list = field(default_factory=list)


@dataclass
class CTResult:
    taxable_income: Decimal = ZERO
    losses_utilised: Decimal = ZERO
    taxable_income_after_losses: Decimal = ZERO
    threshold_applied: Decimal = ZERO
    tax_liability: Decimal = ZERO
    losses_carried_forward: Decimal = ZERO
    regime: str = "Standard"
    qfzp_de_minimis_met: object = None
    notes: list = field(default_factory=list)


def sbr_ineligibility_reasons(inputs):
    """Reasons Small Business Relief cannot be elected (empty list = eligible)."""
    reasons = []
    limit = settings.SMALL_BUSINESS_RELIEF_LIMIT_AED
    if inputs.qfzp:
        reasons.append("A Qualifying Free Zone Person cannot elect Small Business Relief.")
    if inputs.period_start and inputs.period_start < settings.SMALL_BUSINESS_RELIEF_FIRST_PERIOD_START:
        reasons.append("Small Business Relief applies only to tax periods starting on or after 1 June 2023.")
    last_end = settings.SMALL_BUSINESS_RELIEF_LAST_PERIOD_END
    if inputs.period_end and inputs.period_end > last_end:
        reasons.append(f"Small Business Relief is available only for tax periods ending on or before {last_end:%d %B %Y}.")
    if not inputs.total_revenue or inputs.total_revenue <= 0:
        reasons.append("Enter the period's total revenue to test the AED 3 million limit.")
    elif inputs.total_revenue > limit:
        reasons.append(f"Revenue of AED {inputs.total_revenue:,.2f} is above the AED {limit:,.0f} limit.")
    over = [r for r in inputs.prior_period_revenues if r and r > limit]
    if over:
        reasons.append("Revenue in an earlier tax period exceeded AED 3 million, so the relief is no longer available.")
    return reasons


def qfzp_de_minimis(inputs):
    """(met, limit). Non-qualifying revenue may not exceed the lower of 5% of revenue or AED 5M."""
    if not inputs.total_revenue or inputs.total_revenue <= 0:
        return None, None
    limit = min(inputs.total_revenue * settings.QFZP_DE_MINIMIS_PERCENT, settings.QFZP_DE_MINIMIS_CAP_AED)
    return inputs.qfzp_non_qualifying_revenue <= limit, money(limit)


def _standard(inputs, result):
    rate = settings.CORPORATE_TAX_RATE
    threshold = settings.CORPORATE_TAX_THRESHOLD_AED
    ti = result.taxable_income
    bf = max(ZERO, inputs.losses_brought_forward or ZERO)
    if ti <= 0:
        result.losses_utilised = ZERO
        result.taxable_income_after_losses = ZERO
        result.losses_carried_forward = money(bf + (-ti))
        if ti < 0:
            result.notes.append(f"Tax loss of AED {-ti:,.2f} added to losses carried forward.")
    else:
        cap = money(ti * settings.CT_LOSS_OFFSET_CAP)
        used = min(bf, cap)
        result.losses_utilised = money(used)
        result.taxable_income_after_losses = money(ti - used)
        result.losses_carried_forward = money(bf - used)
        if used:
            result.notes.append(f"Losses of AED {used:,.2f} used (capped at 75% of taxable income).")
    result.threshold_applied = threshold
    result.tax_liability = money(max(ZERO, result.taxable_income_after_losses - threshold) * rate)


def compute(inputs):
    result = CTResult()
    result.taxable_income = money(
        (inputs.accounting_net_profit or ZERO) - (inputs.exempt_income or ZERO) + (inputs.non_deductible_expenses or ZERO)
    )
    bf = max(ZERO, inputs.losses_brought_forward or ZERO)

    if inputs.qfzp:
        met, limit = qfzp_de_minimis(inputs)
        result.qfzp_de_minimis_met = met
        if met is False:
            result.regime = "Standard (QFZP status lost)"
            result.notes.append(
                f"Non-qualifying revenue of AED {inputs.qfzp_non_qualifying_revenue:,.2f} exceeds the de minimis "
                f"limit of AED {limit:,.2f}. The entity loses QFZP status for this period and the next four, and is "
                "taxed at the standard rates."
            )
            _standard(inputs, result)
            return result
        result.regime = "Qualifying Free Zone Person"
        if met is None:
            result.notes.append("Enter total revenue to run the de minimis test.")
        non_qualifying = max(ZERO, inputs.qfzp_non_qualifying_income or ZERO)
        result.taxable_income_after_losses = money(non_qualifying)
        result.threshold_applied = ZERO
        result.tax_liability = money(non_qualifying * settings.CORPORATE_TAX_RATE)
        result.losses_carried_forward = money(bf)
        result.notes.append("0% on qualifying income; 9% on non-qualifying taxable income, with no AED 375,000 band.")
        return result

    if inputs.sbr_elected:
        reasons = sbr_ineligibility_reasons(inputs)
        if reasons:
            result.notes.extend(["Small Business Relief not applied: " + r for r in reasons])
            _standard(inputs, result)
            return result
        result.regime = "Small Business Relief"
        result.taxable_income_after_losses = ZERO
        result.tax_liability = ZERO
        result.losses_carried_forward = money(bf)
        result.notes.append(
            "Small Business Relief: treated as having no taxable income. Losses are not used this period, "
            "and any loss from this period cannot be carried forward."
        )
        return result

    _standard(inputs, result)
    return result

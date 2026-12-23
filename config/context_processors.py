import re

from django.conf import settings

from apps.app_version import VERSION

FIRM_KEYS = (
    "FIRM_NAME", "FIRM_TRN", "FIRM_CORPORATE_TAX_TRN", "FIRM_TRADE_LICENSE", "FIRM_LICENSING_AUTHORITY",
    "FIRM_EMIRATE", "FIRM_EMAIL", "FIRM_PHONE", "FIRM_ADDRESS", "FIRM_BANK_NAME",
    "FIRM_BANK_ACCOUNT_NAME", "FIRM_IBAN",
)


def firm_profile_complete():
    """A tax invoice must carry the supplier's name, address and a valid 15-digit TRN."""
    return bool(
        settings.FIRM_NAME
        and settings.FIRM_ADDRESS
        and re.fullmatch(r"100\d{12}", (settings.FIRM_TRN or "").replace(" ", ""))
    )


def uae_firm_info(request):
    """Firm details for templates. Values come only from settings / environment."""
    context = {key: getattr(settings, key, "") for key in FIRM_KEYS}
    context.update(
        {
            "FIRM_DISPLAY_NAME": settings.FIRM_NAME or "Trackwise Tax Consultant",
            "FIRM_PROFILE_COMPLETE": firm_profile_complete(),
            "CURRENCY_CODE": settings.CURRENCY_CODE,
            "VAT_STANDARD_RATE": settings.VAT_STANDARD_RATE,
            "VAT_RATE_PERCENT": int(settings.VAT_STANDARD_RATE * 100),
            "APP_VERSION": VERSION,
        }
    )
    return context

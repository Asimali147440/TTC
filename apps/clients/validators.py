import re
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

def validate_uae_trn(value):
    """
    Validates UAE Federal Tax Authority (FTA) 15-digit Tax Registration Number (TRN).
    All valid UAE TRNs consist of exactly 15 numeric digits, starting with 100,
    or can be 'Pending FTA Registration' for newly formed/pre-registration entities.
    """
    if not value:
        return
    clean_val = str(value).strip().replace(" ", "")
    if clean_val.lower().startswith("pending"):
        return
    if not re.match(r'^100\d{12}$', clean_val):
        raise ValidationError(
            _('%(value)s is not a valid UAE TRN. TRN must be exactly 15 digits starting with "100" (or marked as "Pending FTA Registration").'),
            params={'value': value},
        )

def validate_uae_phone(value):
    """
    Validates UAE phone numbers (+971 or 05x).
    """
    if not value:
        return
    clean_val = str(value).strip().replace(" ", "").replace("-", "")
    if not re.match(r'^(\+971|00971|0)?(50|52|54|55|56|58|4|2|3|6|7|9)\d{7}$', clean_val):
        raise ValidationError(
            _('%(value)s is not a valid UAE contact number. Example: +971 4 388 9200 or +971 50 123 4567.'),
            params={'value': value},
        )

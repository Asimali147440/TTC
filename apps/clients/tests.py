from django.test import TestCase
from django.core.exceptions import ValidationError
from apps.clients.validators import validate_uae_trn
from decimal import Decimal

class UAEValidationAndTaxLogicTests(TestCase):
    def test_valid_uae_trn(self):
        """Test valid 15-digit UAE TRNs starting with 100."""
        valid_trns = [
            "100293847500003",
            "100849201900003",
            "100458923100003"
        ]
        for trn in valid_trns:
            try:
                validate_uae_trn(trn)
            except ValidationError:
                self.fail(f"validate_uae_trn raised ValidationError on valid TRN: {trn}")

    def test_invalid_uae_trn(self):
        """Test rejection of invalid TRNs."""
        invalid_trns = [
            "200293847500003",  # Doesn't start with 100
            "1002938475",       # Too short (10 digits)
            "10029384750000399",# Too long (17 digits)
            "100ABCD47500003",  # Contains alphabets
        ]
        for trn in invalid_trns:
            with self.assertRaises(ValidationError):
                validate_uae_trn(trn)

    def test_uae_vat_5_percent_computation(self):
        """Test 5% standard VAT calculation."""
        subtotal = Decimal('25000.00')
        vat_rate = Decimal('0.05')
        vat_amount = round(subtotal * vat_rate, 2)
        total = subtotal + vat_amount
        self.assertEqual(vat_amount, Decimal('1250.00'))
        self.assertEqual(total, Decimal('26250.00'))

    def test_uae_corporate_tax_9_percent_computation(self):
        """Test UAE Corporate Tax 9% on income exceeding AED 375,000."""
        # Case 1: Taxable income <= AED 375,000 -> Tax is AED 0
        income_small = Decimal('320000.00')
        tax_small = max(Decimal('0.00'), income_small - Decimal('375000.00')) * Decimal('0.09')
        self.assertEqual(tax_small, Decimal('0.00'))

        # Case 2: Taxable income > AED 375,000 (e.g. AED 1,000,000)
        # Taxable amount = 1,000,000 - 375,000 = 625,000
        # Tax = 625,000 * 0.09 = 56,250
        income_large = Decimal('1000000.00')
        taxable_above = income_large - Decimal('375000.00')
        tax_large = round(taxable_above * Decimal('0.09'), 2)
        self.assertEqual(tax_large, Decimal('56250.00'))

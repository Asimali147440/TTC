"""Read a sales/purchase register (CSV or Excel) and total it into VAT 201 boxes.

One row per invoice or line. Columns (header names are not case-sensitive):

  type       sale | purchase
  category   standard | zero | exempt | reverse_charge | import | tourist_refund | out_of_scope
  emirate    required for standard-rated sales (Abu Dhabi, Dubai, Sharjah, Ajman, Umm Al Quwain,
             Ras Al Khaimah, Fujairah)
  net_amount amount excluding VAT, AED
  vat_amount optional; for standard-rated purchases, the recoverable VAT (defaults to 5% of net)
  date       optional; if present it must fall inside the return period
  reference  optional; invoice number, for the error report
"""
import csv
import hashlib
import io
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.conf import settings

from apps.core.utils import money

from .models import EMIRATE_FIELD

MAX_ROWS = 20000
MAX_BYTES = 5 * 1024 * 1024
MAX_ERRORS = 50

HEADER_ALIASES = {
    "type": "type", "transaction_type": "type", "sale_or_purchase": "type",
    "category": "category", "vat_category": "category", "tax_category": "category", "treatment": "category",
    "emirate": "emirate", "place_of_supply": "emirate",
    "net_amount": "net_amount", "net": "net_amount", "amount": "net_amount", "taxable_amount": "net_amount",
    "net_amount_aed": "net_amount", "amount_excl_vat": "net_amount",
    "vat_amount": "vat_amount", "vat": "vat_amount", "vat_aed": "vat_amount", "tax_amount": "vat_amount",
    "date": "date", "invoice_date": "date", "tax_date": "date",
    "reference": "reference", "invoice_number": "reference", "invoice_no": "reference", "ref": "reference",
}
CATEGORY_ALIASES = {
    "standard": "standard", "standard_rated": "standard", "sr": "standard", "5%": "standard", "5": "standard",
    "zero": "zero", "zero_rated": "zero", "zr": "zero", "0%": "zero", "export": "zero",
    "exempt": "exempt", "ex": "exempt",
    "reverse_charge": "reverse_charge", "rcm": "reverse_charge", "rc": "reverse_charge",
    "import": "import", "imports": "import", "customs": "import",
    "tourist_refund": "tourist_refund", "tourist": "tourist_refund",
    "out_of_scope": "out_of_scope", "oos": "out_of_scope", "outside_scope": "out_of_scope",
}
EMIRATES = {name.lower().replace(" ", ""): name for name in EMIRATE_FIELD}
EMIRATES.update({"ad": "Abu Dhabi", "auh": "Abu Dhabi", "dxb": "Dubai", "shj": "Sharjah", "ajm": "Ajman",
                 "uaq": "Umm Al Quwain", "rak": "Ras Al Khaimah", "fuj": "Fujairah"})

TEMPLATE_ROWS = [
    ["type", "category", "emirate", "net_amount", "vat_amount", "date", "reference"],
    ["sale", "standard", "Dubai", "10000.00", "", "2026-10-05", "INV-001"],
    ["sale", "standard", "Abu Dhabi", "2500.00", "", "2026-10-12", "INV-002"],
    ["sale", "zero", "", "8000.00", "", "2026-10-20", "INV-003"],
    ["sale", "exempt", "", "1200.00", "", "2026-11-02", "INV-004"],
    ["purchase", "standard", "", "4000.00", "200.00", "2026-11-08", "BILL-17"],
    ["purchase", "reverse_charge", "", "3000.00", "", "2026-11-15", "BILL-18"],
    ["purchase", "import", "", "6000.00", "", "2026-12-01", "CUSTOMS-55"],
]


class ImportError_(Exception):
    pass


@dataclass
class ImportResult:
    filename: str
    sha256: str
    rows: int = 0
    skipped: int = 0
    errors: list = field(default_factory=list)
    totals: dict = field(default_factory=dict)

    @property
    def ok(self):
        return not self.errors and self.rows > 0


def _norm(value):
    return str(value or "").strip().lower().replace("-", "_").replace(" ", "_")


def _decimal(value):
    if value is None or value == "":
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    text = str(value).strip().replace(",", "").replace("AED", "").replace("aed", "").strip()
    if text.startswith("(") and text.endswith(")"):
        text = "-" + text[1:-1]
    return Decimal(text)


def _date(value):
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(text)


def _rows_from_upload(upload):
    data = upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ImportError_("The file is larger than 5 MB. Split it by month and import each part.")
    digest = hashlib.sha256(data).hexdigest()
    name = (upload.name or "").lower()
    if name.endswith(".xlsx"):
        if not data.startswith(b"PK"):
            raise ImportError_("This does not look like an Excel .xlsx file.")
        from openpyxl import load_workbook

        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:  # corrupt workbook
            raise ImportError_("The Excel file could not be read.") from exc
        ws = wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True, max_row=MAX_ROWS + 2)]
        wb.close()
    elif name.endswith(".csv") or name.endswith(".txt"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = list(csv.reader(io.StringIO(text), dialect))
    else:
        raise ImportError_("Upload a .csv or .xlsx file.")
    return digest, rows


def parse(upload, period_start=None, period_end=None):
    digest, rows = _rows_from_upload(upload)
    result = ImportResult(filename=upload.name, sha256=digest)
    rows = [r for r in rows if any(c not in (None, "") for c in r)]
    if not rows:
        raise ImportError_("The file is empty.")
    header = [HEADER_ALIASES.get(_norm(h), "") for h in rows[0]]
    missing = {"type", "category", "net_amount"} - set(header)
    if missing:
        raise ImportError_("Missing column(s): " + ", ".join(sorted(missing)) + ". Download the template to see the layout.")
    if len(rows) - 1 > MAX_ROWS:
        raise ImportError_(f"More than {MAX_ROWS:,} rows. Split the file and import each part.")

    zero = Decimal("0")
    t = {f: zero for f in EMIRATE_FIELD.values()}
    t.update(tourist_refunds_aed=zero, reverse_charge_supplies_aed=zero, zero_rated_supplies_aed=zero,
             exempt_supplies_aed=zero, imports_aed=zero, standard_rated_expenses_aed=zero,
             recoverable_input_vat_aed=zero)
    rate = settings.VAT_STANDARD_RATE

    def error(line, ref, message):
        if len(result.errors) < MAX_ERRORS:
            result.errors.append({"line": line, "reference": ref, "message": message})
        elif len(result.errors) == MAX_ERRORS:
            result.errors.append({"line": "", "reference": "", "message": "More errors not shown."})

    for line_no, raw in enumerate(rows[1:], start=2):
        row = {header[i]: raw[i] for i in range(min(len(header), len(raw))) if header[i]}
        ref = str(row.get("reference") or "")[:40]
        kind = _norm(row.get("type"))
        kind = {"s": "sale", "sales": "sale", "p": "purchase", "purchases": "purchase", "expense": "purchase"}.get(kind, kind)
        category = CATEGORY_ALIASES.get(_norm(row.get("category")))
        if kind not in ("sale", "purchase"):
            error(line_no, ref, "type must be 'sale' or 'purchase'.")
            continue
        if category is None:
            error(line_no, ref, f"Unknown category '{row.get('category') or ''}'.")
            continue
        try:
            net = _decimal(row.get("net_amount"))
            vat = _decimal(row.get("vat_amount"))
        except (InvalidOperation, ValueError):
            error(line_no, ref, "net_amount and vat_amount must be numbers.")
            continue
        if net is None:
            error(line_no, ref, "net_amount is empty.")
            continue
        try:
            when = _date(row.get("date"))
        except ValueError:
            error(line_no, ref, "Date not understood. Use YYYY-MM-DD or DD/MM/YYYY.")
            continue
        if when and period_start and period_end and not (period_start <= when <= period_end):
            error(line_no, ref, f"Date {when:%d %b %Y} is outside the return period.")
            continue

        if category == "out_of_scope":
            result.skipped += 1
        elif kind == "sale" and category == "standard":
            emirate = EMIRATES.get(_norm(row.get("emirate")).replace("_", ""))
            if not emirate:
                error(line_no, ref, "Standard-rated sales need an emirate (e.g. Dubai, Abu Dhabi).")
                continue
            t[EMIRATE_FIELD[emirate]] += net
        elif kind == "sale" and category == "zero":
            t["zero_rated_supplies_aed"] += net
        elif kind == "sale" and category == "exempt":
            t["exempt_supplies_aed"] += net
        elif kind == "sale" and category == "tourist_refund":
            t["tourist_refunds_aed"] += net
        elif kind == "purchase" and category == "reverse_charge":
            t["reverse_charge_supplies_aed"] += net
        elif kind == "purchase" and category == "import":
            t["imports_aed"] += net
        elif kind == "purchase" and category == "standard":
            t["standard_rated_expenses_aed"] += net
            t["recoverable_input_vat_aed"] += vat if vat is not None else money(net * rate)
        elif kind == "purchase" and category in ("zero", "exempt"):
            result.skipped += 1  # no input VAT to recover
        else:
            error(line_no, ref, f"A {kind} cannot have category '{category}'.")
            continue
        result.rows += 1

    result.totals = {k: str(money(v)) for k, v in t.items()}
    return result


def template_csv():
    buffer = io.StringIO()
    csv.writer(buffer).writerows(TEMPLATE_ROWS)
    return "\ufeff" + buffer.getvalue()

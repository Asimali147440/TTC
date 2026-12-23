"""Turn django-simple-history records into readable "who changed what" rows."""

HIDDEN = {"id", "created_at", "updated_at", "history_id", "history_date", "history_user", "history_type",
          "history_change_reason", "calendar_token"}


def change_rows(obj, limit=15):
    """[(record, [(label, old, new), ...])] newest first. Diffs only the records shown, plus one older for context."""
    if not hasattr(obj, "history"):
        return []
    records = list(obj.history.select_related("history_user").order_by("-history_date", "-history_id")[: limit + 1])
    model = type(obj)
    rows = []
    for index, record in enumerate(records[:limit]):
        older = records[index + 1] if index + 1 < len(records) else None
        changes = []
        if older is not None and record.history_type == "~":
            delta = record.diff_against(older)
            for change in delta.changes:
                if change.field in HIDDEN:
                    continue
                try:
                    label = model._meta.get_field(change.field).verbose_name
                except Exception:
                    label = change.field
                changes.append((_label(label), _show(change.old), _show(change.new)))
            if not changes:
                continue
        rows.append((record, changes))
    return rows


ACRONYMS = {"vat": "VAT", "trn": "TRN", "ct": "CT", "arn": "ARN", "fta": "FTA", "asp": "ASP", "qfzp": "QFZP", "sbr": "SBR"}


def _label(label):
    """'recoverable input vat aed' -> 'Recoverable input VAT (AED)'."""
    words = str(label).split()
    money = bool(words) and words[-1].lower() == "aed"
    if money:
        words = words[:-1]
    words = [ACRONYMS.get(w.lower(), w) for w in words]
    text = " ".join(words) + (" (AED)" if money else "")
    return text[:1].upper() + text[1:]


def _show(value):
    from decimal import Decimal

    if value in (None, ""):
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, Decimal):
        return f"{value:,.2f}"
    text = str(value)
    return text if len(text) <= 80 else text[:77] + "…"

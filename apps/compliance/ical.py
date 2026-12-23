"""Minimal iCalendar (RFC 5545) writer for the deadline feed."""
from datetime import timedelta

from django.utils import timezone


def _escape(text):
    return (str(text).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n"))


def _fold(line):
    raw = line.encode("utf-8")
    if len(raw) <= 75:
        return line
    parts, current = [], b""
    for ch in line:
        b = ch.encode("utf-8")
        if len(current) + len(b) > (75 if not parts else 74):
            parts.append(current.decode("utf-8"))
            current = b""
        current += b
    parts.append(current.decode("utf-8"))
    return "\r\n ".join(parts)


def build(deadlines, calendar_name, site_url):
    stamp = timezone.now().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Trackwise//Tax Deadlines//EN", "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH", f"X-WR-CALNAME:{_escape(calendar_name)}", "X-WR-TIMEZONE:Asia/Dubai",
        "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H",
    ]
    for d in deadlines:
        summary = f"{d.client.legal_name}: {d.title}"
        description = d.kind
        if d.amount is not None:
            description += f"\nAmount: AED {d.amount:,.2f}"
        if d.penalty:
            description += f"\nEstimated penalty so far: AED {d.penalty:,.2f}"
        lines += [
            "BEGIN:VEVENT",
            f"UID:{d.uid}@trackwise",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{d.date:%Y%m%d}",
            f"DTEND;VALUE=DATE:{(d.date + timedelta(days=1)):%Y%m%d}",
            f"SUMMARY:{_escape(summary)}",
            f"DESCRIPTION:{_escape(description)}",
            f"URL:{site_url}{d.url}",
            "TRANSP:TRANSPARENT",
            "BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_escape(summary)}", "TRIGGER:-P3D", "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"

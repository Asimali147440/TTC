from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string
from django.utils import timezone

from apps.accounts.models import User
from apps.compliance import deadlines
from apps.core.utils import absolute_url


class Command(BaseCommand):
    help = "Email each staff member their upcoming and overdue deadlines. Run once a day (e.g. 7:00)."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Print the emails instead of sending them.")

    def handle(self, *args, **options):
        today = timezone.localdate()
        sent = 0
        users = (User.objects.filter(is_active=True).exclude(email="")
                 .filter(profile__email_reminders=True).select_related("profile"))
        for user in users:
            items = deadlines.for_user_digest(user, today, settings.REMINDER_DAYS_AHEAD)
            if not items:
                continue
            overdue = [d for d in items if d.overdue]
            body = render_to_string("emails/deadline_digest.txt", {
                "user": user, "items": items, "overdue": overdue, "today": today,
                "site": absolute_url(""), "days": settings.REMINDER_DAYS_AHEAD,
                "calendar_url": absolute_url("/compliance/calendar/"),
            })
            subject = (f"{settings.EMAIL_SUBJECT_PREFIX}{len(overdue)} overdue, "
                       f"{len(items) - len(overdue)} due in the next {settings.REMINDER_DAYS_AHEAD} days")
            if options["dry_run"]:
                self.stdout.write(f"--- To: {user.email}\nSubject: {subject}\n{body}")
            else:
                send_mail(subject, body, None, [user.email])
            sent += 1
        if not settings.SITE_URL:
            self.stdout.write(self.style.WARNING("SITE_URL is not set, so links in the emails are not clickable."))
        if not settings.EMAIL_CONFIGURED and not options["dry_run"]:
            self.stdout.write(self.style.WARNING("EMAIL_HOST is not set, so no email actually left the server."))
        self.stdout.write(self.style.SUCCESS(f"Reminder emails prepared for {sent} staff member(s)."))

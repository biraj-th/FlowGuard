"""
python manage.py verify_audit_chain

The same check as GET /api/audit/verify/, for a scheduled job: exits with
status 1 when the chain is broken, so cron or CI can raise the alarm.
"""

from django.core.management.base import BaseCommand, CommandError

from audit.services import verify_chain


class Command(BaseCommand):
    help = "Verify the audit hash chain; exit status 1 if it is broken."

    def handle(self, *args, **options):
        result = verify_chain()
        if not result["valid"]:
            raise CommandError(f"Audit chain BROKEN at entry #{result['broken_at']} "
                               f"({result['error']}): {result['detail']}")
        self.stdout.write(self.style.SUCCESS(
            f"Audit chain intact: {result['checked']} entries, last hash {result['last_hash']}"
        ))

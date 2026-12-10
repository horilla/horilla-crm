"""Store today's historical trend snapshots now (the scheduled job does this daily)."""

from django.core.management.base import BaseCommand

from horilla.contrib.reports.models import HistoricalSnapshot, HistoricalTrendModel


class Command(BaseCommand):
    """Run the snapshot job once, e.g. to start collecting history right away."""

    help = "Store today's snapshots of every tracked model and thin old rows."

    def handle(self, *args, **options):
        written = HistoricalTrendModel.take_snapshots()
        pruned = HistoricalSnapshot.prune()
        for label, count in written.items():
            self.stdout.write(f"{label}: {count} rows written")
        self.stdout.write(f"{pruned} old rows thinned")

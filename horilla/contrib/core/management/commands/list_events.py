"""List the events that have listeners, and which functions listen."""

from django.core.management.base import BaseCommand

from horilla.contrib.core.events import registered_events


class Command(BaseCommand):
    """Show every event with at least one listener."""

    help = "List the events that have listeners and the functions that listen."

    def handle(self, *args, **options):
        events = registered_events()
        if not events:
            self.stdout.write("No events have listeners.")
            return
        for name, listeners in events.items():
            self.stdout.write(name)
            for path in listeners:
                self.stdout.write(f"    {path}")

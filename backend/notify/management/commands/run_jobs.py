import time

from django.core.management.base import BaseCommand

from notify.jobs import run_all


class Command(BaseCommand):
    help = "Run scheduled jobs (alerts, daily summaries, recurring expenses, eTIMS retries). Use --loop in a worker."

    def add_arguments(self, parser):
        parser.add_argument("--loop", action="store_true", help="Keep running, once every --interval seconds")
        parser.add_argument("--interval", type=int, default=60)

    def handle(self, *args, loop=False, interval=60, **opts):
        while True:
            summary = run_all()
            self.stdout.write(f"jobs: {summary}")
            if not loop:
                return
            time.sleep(interval)

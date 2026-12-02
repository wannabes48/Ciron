from datetime import timedelta

from django.db import migrations
from django.utils import timezone

# Keep in step with frontend/src/site/config.js (the public pricing page).
PLANS = [
    dict(code="starter", name="Starter", monthly_price=1500, yearly_price=15000, max_branches=1, max_users=2, max_products=1000,
         features=["batches"], sort=1),
    dict(code="growth", name="Growth", monthly_price=3500, yearly_price=35000, max_branches=2, max_users=8, max_products=0,
         features=["credit", "purchasing", "expenses", "roles", "batches", "mpesa_stk", "etims"], sort=2),
    dict(code="wholesale", name="Wholesale", monthly_price=7500, yearly_price=75000, max_branches=5, max_users=0, max_products=0,
         features=["credit", "purchasing", "expenses", "roles", "tiers", "orders", "transfers", "batches", "mpesa_stk", "etims"], sort=3),
    dict(code="enterprise", name="Enterprise", monthly_price=15000, yearly_price=150000, max_branches=0, max_users=0, max_products=0,
         features=["credit", "purchasing", "expenses", "roles", "tiers", "orders", "transfers", "batches", "mpesa_stk", "etims"],
         sort=4, is_public=False),
]


def seed(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    Subscription = apps.get_model("billing", "Subscription")
    Business = apps.get_model("core", "Business")
    for p in PLANS:
        Plan.objects.update_or_create(code=p["code"], defaults=p)
    growth = Plan.objects.get(code="growth")
    trial_end = timezone.localdate() + timedelta(days=14)
    for b in Business.objects.all():
        Subscription.objects.get_or_create(business=b, defaults={"plan": growth, "trial_ends": trial_end})


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial"), ("core", "0002_contactmessage")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]

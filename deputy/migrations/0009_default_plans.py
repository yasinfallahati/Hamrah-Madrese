from django.db import migrations

DEFAULT_PLANS = [
    {
        "name": "اشتراک ماهانه",
        "duration_days": 30,
        "price": 1_000_000,
        "original_price": None,
        "description": "دسترسی کامل به همهٔ امکانات سامانه",
        "order": 1,
    },
    {
        "name": "اشتراک سالانه",
        "duration_days": 365,
        "price": 10_000_000,
        "original_price": 12_000_000,
        "description": "دسترسی کامل به همهٔ امکانات سامانه برای یک سال",
        "order": 2,
    },
]


def add_default_plans(apps, schema_editor):
    Plan = apps.get_model("deputy", "Plan")
    if not Plan.objects.exists():
        for plan in DEFAULT_PLANS:
            Plan.objects.create(**plan)


class Migration(migrations.Migration):
    dependencies = [("deputy", "0008_subscriptions_and_payments")]

    operations = [migrations.RunPython(add_default_plans, migrations.RunPython.noop)]

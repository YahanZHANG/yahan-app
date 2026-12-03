from django.db import migrations


# 2026-12: 自動取得をはっきり禁止している Blick・Watson 以外を再開する
RESUMED_SOURCES = [
    "20 Minuten",
    "Nau.ch",
    "SWI swissinfo.ch",
]


def forwards(apps, schema_editor):

    NewsSource = apps.get_model("news", "NewsSource")

    NewsSource.objects.filter(
        name__in=RESUMED_SOURCES,
    ).update(
        is_active=True,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("news", "0022_digest_articles"),
    ]

    operations = [
        migrations.RunPython(
            forwards,
            migrations.RunPython.noop,
        ),
    ]

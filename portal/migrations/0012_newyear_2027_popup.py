# 2027年の新年のあいさつ (2027-01-01 Taro)。すべてのアプリで、端末ごとに1回だけ。1/15 いっぱいで終わる。
# 中身は管理画面「ポップアップ（各アプリ）」で直せる (保存し直すと、閉じた人にももう一度出る)。
import datetime
from zoneinfo import ZoneInfo

from django.db import migrations

TITLE = "あけましておめでとうございます"


def add_popup(apps, schema_editor):
    AppPopup = apps.get_model("portal", "AppPopup")
    if AppPopup.objects.filter(app="all", title=TITLE).exists():
        return
    AppPopup.objects.create(
        app="all",
        is_active=True,
        emoji="🎍",
        title=TITLE,
        body="2026年はYappを支えてくださり、本当にありがとうございました。\n2027年もどうぞよろしくお願いいたします。",
        frequency="once",
        audience="all",
        home_only=True,
        ends_at=datetime.datetime(2027, 1, 16, 0, 0, tzinfo=ZoneInfo("Europe/Zurich")),
        order=0,
    )


def remove_popup(apps, schema_editor):
    apps.get_model("portal", "AppPopup").objects.filter(app="all", title=TITLE).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("portal", "0011_alter_apppopup_app"),
    ]

    operations = [
        migrations.RunPython(add_popup, remove_popup),
    ]

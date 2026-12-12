from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("washoku", "0059_home_season_autumn"),
    ]

    operations = [
        migrations.AlterField(
            model_name="displaysettings",
            name="home_season",
            field=models.CharField(
                choices=[
                    ("auto", "自動 (時期に合わせる)"),
                    ("none", "いつものデザイン"),
                    ("halloween", "ハロウィン"),
                    ("autumn", "秋（紅葉・食欲の秋）"),
                    ("christmas", "クリスマス"),
                ],
                default="auto",
                help_text="自動: ハロウィンは10月18日〜31日、秋は11月1日〜30日、クリスマスは12月1日〜26日",
                max_length=20,
                verbose_name="HOME上部の季節のデザイン",
            ),
        ),
    ]

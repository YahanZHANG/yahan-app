"""
スイス生活の知恵袋 (スイス在住日本人の掲示板)

- 質問と答え (知恵袋): 事前アンケートの質問・回答 (公開に同意したもの) が最初の中身
- つぶやき: 短い書き込み。返信と「役に立った」
- ゆずりあい: ゆずります・ください・貸します・借りたい (お金のやりとりはしない)
- 募集・告知: お店・教室・イベント・仲間・シッター。1人1件、30日で自動で終わる
- 品物と告知には、出した人と送った人の2人だけのやりとり (ItemRequest + Message)。
  連絡先は公開しない。
- お知らせ (Notification): 答え・返信・やりとりが届いたら、右上の🔔に出る
"""

from datetime import timedelta

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

from pre_survey.models import REGION_CHOICES, Theme


THEME_CHOICES = [(value, label) for value, label in Theme.choices]

# 掲示板で選ぶ地域 (アンケートと同じ分類。「その他」は使わず、空 = スイス全体)
BOARD_REGION_CHOICES = [(value, label) for value, label in REGION_CHOICES if value != "other"]


class BoardSettings(models.Model):
    """掲示板の設定 (1行だけ)"""

    is_open = models.BooleanField(
        "公開する",
        default=False,
        help_text="オフの間は、運営 (スタッフ) だけが見られます。ほかの人には「準備中」の画面が出ます。",
    )
    SEASON_CHOICES = [
        ("auto", "自動（時期に合わせる）"),
        ("none", "いつものデザイン"),
        ("spring", "春（桜）"),
        ("nationalday", "スイス建国記念日（8月1日）"),
        ("halloween", "ハロウィン"),
        ("autumn", "秋（紅葉）"),
        ("christmas", "クリスマス"),
        ("newyear", "お正月"),
    ]
    hero_season = models.CharField(
        "HOME上部の季節のデザイン",
        max_length=20,
        choices=SEASON_CHOICES,
        default="auto",
        help_text="自動: 春 4/1〜4/25、建国記念日 7/25〜8/1、ハロウィン 10/18〜10/31、秋 11月、クリスマス 12/1〜12/26、お正月 12/30〜1/15",
    )
    columns_open = models.BooleanField(
        "コラムをみんなに見せる",
        default=False,
        help_text="オフの間、コラム・リンク集は運営 (スタッフ) だけが見られます。オンにすると、「公開」にしたコラムがみんなに見えます。",
    )
    preview_key = models.CharField(
        "先行公開のリンクの鍵",
        max_length=40,
        blank=True,
        help_text="公開前でも、この鍵つきのリンクを開いた人は掲示板を見られます。管理画面のボタンで作り直すと、古いリンクは使えなくなります。",
    )
    rules_updated_at = models.DateTimeField(
        "ルールを更新した日時",
        null=True,
        blank=True,
        help_text="ルールを変えたら、ここを「今日」「現在」にして保存してください。これより前に同意した人には、次に書きこむときにもう一度同意の画面が出ます。",
    )
    release_start = models.DateField(
        "小出しを始めた日",
        null=True,
        blank=True,
        help_text="アンケートから取り込んだ質問を、この日から毎日少しずつ公開します。「公開する」をオンにした日が自動で入ります。",
    )
    release_first = models.PositiveIntegerField(
        "最初に出すアンケートの質問の数",
        default=30,
        help_text="公開の日 (と、公開前の先行リンク) に見せる、アンケートから取り込んだ質問の数",
    )
    release_per_day = models.PositiveIntegerField(
        "毎日ふやす質問の数",
        default=3,
        help_text="小出しを始めた日の翌日から、毎朝この数だけ、公開待ちの質問を公開します (答えもいっしょに)。0 なら止まります。",
    )
    release_open_first = models.PositiveIntegerField(
        "最初に出す「答え待ち」の質問の数",
        default=10,
        help_text="アンケートから取り込んだ質問のうち、答えが0〜1件のもの (答えを集めたい質問) を最初に見せる数",
    )
    release_open_per_day = models.PositiveIntegerField(
        "毎日ふやす「答え待ち」の質問の数",
        default=2,
        help_text="小出しを始めた日の翌日から、毎朝この数だけ、答えが0〜1件の質問を公開します。0 なら止まります。",
    )
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        verbose_name = "掲示板の設定"
        verbose_name_plural = "掲示板の設定"

    def __str__(self):
        return "掲示板の設定"

    @classmethod
    def current(cls):
        settings_row, _ = cls.objects.get_or_create(pk=1)
        return settings_row

    def save(self, *args, **kwargs):
        # 公開した日から、アンケートの質問の小出しを始める
        if self.is_open and not self.release_start:
            self.release_start = timezone.localdate()
            if kwargs.get("update_fields") is not None:
                kwargs["update_fields"] = list(kwargs["update_fields"]) + ["release_start"]
        super().save(*args, **kwargs)

    def released_target(self, today=None, open_pool=False):
        """今日までに見せてよい、アンケートから取り込んだ質問の数 (open_pool: 答えが0〜1件の枠)"""

        today = today or timezone.localdate()
        days = max(0, (today - self.release_start).days) if self.release_start else 0
        if open_pool:
            return self.release_open_first + self.release_open_per_day * days
        return self.release_first + self.release_per_day * days

    def new_preview_key(self):
        import secrets

        self.preview_key = secrets.token_urlsafe(12)
        self.save(update_fields=["preview_key", "updated_at"])
        return self.preview_key

    def season(self, today):
        """HOME上部に使う季節のデザイン ("" ならいつもの)"""

        if self.hero_season == "none":
            return ""
        if self.hero_season != "auto":
            return self.hero_season
        month, day = today.month, today.day
        if month == 4 and day <= 25:
            return "spring"
        if (month == 7 and day >= 25) or (month == 8 and day == 1):
            return "nationalday"
        if month == 10 and day >= 18:
            return "halloween"
        if month == 11:
            return "autumn"
        if month == 12 and day <= 26:
            return "christmas"
        if (month == 12 and day >= 30) or (month == 1 and day <= 15):
            return "newyear"
        return ""


# 管理画面で投稿者を「Yapp編集部」に変えられる (2026-11-23 Taro)。編集部のアカウントは yapp_editorial (ログイン不可)
EDITORIAL_NAME = "Yapp編集部"
EDITORIAL_USERNAME = "yapp_editorial"


class Status(models.TextChoices):
    PUBLISHED = "published", "公開"
    HIDDEN = "hidden", "非公開"


# アンケートから取り込んだ質問は「公開待ち」から少しずつ公開する (質問だけの状態)
QUEUED = "queued"
QUESTION_STATUS_CHOICES = Status.choices + [(QUEUED, "公開待ち（アンケートから小出し）")]


class Question(models.Model):

    class Source(models.TextChoices):
        MEMBER = "member", "利用者"
        STAFF = "staff", "運営"
        SURVEY = "survey", "事前アンケート"

    body = models.TextField("質問")
    photo_url = models.URLField("写真", max_length=500, blank=True)
    theme = models.CharField("テーマ", max_length=20, choices=THEME_CHOICES, default=Theme.LIFE)
    region = models.CharField("地域", max_length=30, choices=BOARD_REGION_CHOICES, blank=True)
    source = models.CharField("作成者", max_length=10, choices=Source.choices, default=Source.MEMBER)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="投稿者",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="chie_questions",
    )
    nickname = models.CharField("ニックネーム", max_length=30, blank=True)
    status = models.CharField("ステータス", max_length=20, choices=QUESTION_STATUS_CHOICES, default=Status.PUBLISHED, db_index=True)
    # 公開待ちの順番 (小さいものから公開する)
    release_rank = models.PositiveIntegerField("公開の順番", null=True, blank=True, help_text="公開待ちの質問は、小さい数から順に公開されます。")
    release_open = models.BooleanField("答え待ちの枠", default=False, help_text="アンケートで答えが0〜1件だった質問 (答えを集めたい枠で、別に数えて公開)")
    # アンケートで押された「私も知りたい」(取り込み時の数。掲示板で押された分は Interest)
    is_anonymous = models.BooleanField("匿名で質問", default=False, help_text="「匿名さん」と表示し、プロフィールにも出さない。")
    survey_interest_count = models.PositiveIntegerField("アンケートでの「知りたい」", default=0)
    # 事前アンケートの質問 (取り込み元)
    survey_question_id = models.PositiveIntegerField("アンケートの質問ID", null=True, blank=True, unique=True)
    home_pick = models.BooleanField("HOMEの注目に出す", default=False, help_text="オンにすると、HOMEの「今週の注目」に先に出ます。")
    # 新しい答えがついた日時 (HOME の「新しい答え順」)
    last_answered_at = models.DateTimeField("最後の答え", null=True, blank=True, db_index=True)
    best_answer = models.ForeignKey(
        "Answer", verbose_name="ベストアンサー", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
        help_text="質問した人 (または運営) が選んだ回答",
    )
    solved_at = models.DateTimeField("解決した日時", null=True, blank=True, help_text="質問した人が「解決しました」にした日時 (ベストアンサーを選んだときも)")
    edited_at = models.DateTimeField("編集した日時", null=True, blank=True)
    created_at = models.DateTimeField("作成日時", default=timezone.now, db_index=True)
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        verbose_name = "質問"
        verbose_name_plural = "質問"
        ordering = ["-created_at"]

    def __str__(self):
        return self.body[:40]

    @property
    def display_name(self):
        if self.source == self.Source.STAFF:
            return EDITORIAL_NAME if self.nickname == EDITORIAL_NAME else "運営"
        if self.is_anonymous:
            return "匿名さん"
        return self.nickname or "名無しさん"


class Answer(models.Model):

    question = models.ForeignKey(Question, verbose_name="質問", on_delete=models.CASCADE, related_name="answers")
    body = models.TextField("答え")
    photo_url = models.URLField("写真", max_length=500, blank=True)
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="投稿者",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="chie_answers",
    )
    nickname = models.CharField("ニックネーム", max_length=30, blank=True)
    from_survey = models.BooleanField("事前アンケートから", default=False)
    is_staff = models.BooleanField("運営の回答", default=False, help_text="運営の回答は、回答の数に入れません。")
    # 2026-11-23 Taro: 自信のない回答でも書きやすく。回答の最後に小さく「知らんけど」と出る (任意)
    unsure = models.BooleanField("知らんけど", default=False, help_text="オンにすると、回答のあとに小さく「知らんけど」と出ます。")
    home_pick = models.BooleanField("HOMEの注目に出す", default=False, help_text="オンにすると、HOMEの「今週の注目」に先に出ます。")
    status = models.CharField("ステータス", max_length=20, choices=Status.choices, default=Status.PUBLISHED, db_index=True)
    edited_at = models.DateTimeField("編集した日時", null=True, blank=True)
    created_at = models.DateTimeField("作成日時", default=timezone.now)
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        verbose_name = "答え"
        verbose_name_plural = "答え"
        ordering = ["created_at"]

    def __str__(self):
        return self.body[:40]

    @property
    def display_name(self):
        return self.nickname or "名無しさん"


# 回答の数は運営以外の公開中の回答だけ (運営が何回答えても、ほかに誰も答えていなければ 0)
MEMBER_ANSWERS = models.Q(answers__status=Status.PUBLISHED, answers__is_staff=False)


class Interest(models.Model):
    """「私も知りたい」"""

    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name="interests")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chie_interests")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "私も知りたい"
        verbose_name_plural = "私も知りたい"
        constraints = [models.UniqueConstraint(fields=["question", "user"], name="chie_interest_once")]


class Thanks(models.Model):
    """答えへの「参考になった」"""

    answer = models.ForeignKey(Answer, on_delete=models.CASCADE, related_name="thanks")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chie_thanks")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "参考になった"
        verbose_name_plural = "参考になった"
        constraints = [models.UniqueConstraint(fields=["answer", "user"], name="chie_thanks_once")]


class SurveyImport(models.Model):
    """
    事前アンケートから取り込んだ行の記録。
    掲示板で消した質問・答えが、次の取り込みでまた出てこないように残す。
    """

    kind = models.CharField(max_length=10)  # question / answer
    source_id = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "アンケートの取り込み記録"
        verbose_name_plural = "アンケートの取り込み記録"
        constraints = [models.UniqueConstraint(fields=["kind", "source_id"], name="chie_survey_import_once")]


class Genre(models.TextChoices):
    KIDS = "kids", "子ども・育児"
    BOOKS = "books", "本・マンガ"
    FURNITURE = "furniture", "家具・インテリア"
    APPLIANCE = "appliance", "家電"
    KITCHEN = "kitchen", "キッチン・食器"
    CLOTHES = "clothes", "服・靴"
    SPORTS = "sports", "スポーツ・アウトドア"
    OTHER = "other", "その他"


class Item(models.Model):
    """ゆずりあい: ゆずります・ください・貸します・借りたい (どれも無料)"""

    class Kind(models.TextChoices):
        GIVE = "give", "ゆずります"
        WANT = "want", "ください"
        LEND = "lend", "貸します"
        BORROW = "borrow", "借りたい"

    class State(models.TextChoices):
        OPEN = "open", "受付中"
        RESERVED = "reserved", "相手が決まりました"
        DONE = "done", "おわり"

    kind = models.CharField("種類", max_length=10, choices=Kind.choices)
    genre = models.CharField("ジャンル", max_length=20, choices=Genre.choices, default=Genre.OTHER)
    title = models.CharField("品物", max_length=80)
    body = models.TextField("説明", blank=True)
    photo_url = models.URLField("写真", max_length=500, blank=True)
    region = models.CharField("地域", max_length=30, choices=BOARD_REGION_CHOICES, blank=True)
    place = models.CharField("受け渡しの場所", max_length=80, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="出した人", on_delete=models.CASCADE, related_name="chie_items")
    nickname = models.CharField("ニックネーム", max_length=30, blank=True)
    state = models.CharField("状態", max_length=10, choices=State.choices, default=State.OPEN, db_index=True)
    status = models.CharField("ステータス", max_length=20, choices=Status.choices, default=Status.PUBLISHED, db_index=True)
    created_at = models.DateTimeField("作成日時", default=timezone.now, db_index=True)
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        verbose_name = "ゆずりあい"
        verbose_name_plural = "ゆずりあい"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.title}"

    @property
    def display_name(self):
        return self.nickname or "名無しさん"

    @property
    def is_offer(self):
        """出す側 (ゆずります・貸します) か、探す側 (ください・借りたい) か"""
        return self.kind in (self.Kind.GIVE, self.Kind.LEND)

    @property
    def request_word(self):
        """見た人が押すボタンの言葉"""
        return {
            self.Kind.GIVE: "ほしい",
            self.Kind.WANT: "ゆずれます",
            self.Kind.LEND: "借りたい",
            self.Kind.BORROW: "貸せます",
        }[self.kind]

    @property
    def deal_word(self):
        """出した人が相手を決めるときの言葉"""
        return {
            self.Kind.GIVE: "ゆずる",
            self.Kind.WANT: "ゆずってもらう",
            self.Kind.LEND: "貸す",
            self.Kind.BORROW: "借りる",
        }[self.kind]

    def state_label(self):
        if self.state == self.State.DONE:
            return "おわり"
        if self.kind == self.Kind.LEND:
            return "貸し出しできます" if self.state == self.State.OPEN else "貸し出し中"
        if not self.is_offer:
            return "さがしています" if self.state == self.State.OPEN else "見つかりました"
        return self.get_state_display()


class Notice(models.Model):
    """募集・告知。1人1件まで、30日で自動で終わる。"""

    class Kind(models.TextChoices):
        SHOP = "shop", "お店・サービス"
        LESSON = "lesson", "教室・レッスン"
        EVENT = "event", "イベント・集まり"
        FRIENDS = "friends", "仲間・サークル"
        SITTER_FIND = "sitter_find", "シッターを探しています"
        SITTER_OFFER = "sitter_offer", "シッターできます"
        OTHER = "other", "その他"

    SITTER_KINDS = ("sitter_find", "sitter_offer")
    DAYS = 30

    kind = models.CharField("種類", max_length=20, choices=Kind.choices)
    title = models.CharField("タイトル", max_length=80)
    body = models.TextField("内容")
    photo_url = models.URLField("写真", max_length=500, blank=True)
    region = models.CharField("地域", max_length=30, choices=BOARD_REGION_CHOICES, blank=True)
    place = models.CharField("場所", max_length=80, blank=True)
    event_date = models.DateField("日にち", null=True, blank=True)
    link = models.URLField("リンク", max_length=500, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="出した人", on_delete=models.CASCADE, related_name="chie_notices")
    nickname = models.CharField("ニックネーム", max_length=30, blank=True)
    status = models.CharField("ステータス", max_length=20, choices=Status.choices, default=Status.PUBLISHED, db_index=True)
    expires_at = models.DateTimeField("掲載の終わり", db_index=True)
    # 2026-11-26 Taro: PR は自動で付けない。お金をもらっているところだけ運営が付ける (一覧の上・HOME に出る)
    is_pr = models.BooleanField("PR", default=False, db_index=True, help_text="お金をもらっている宣伝だけ。印が付き、宣伝の一覧のいちばん上と HOME に出ます。")
    is_sample = models.BooleanField("テスト用（架空）", default=False, help_text="先行テスト用の架空の告知。「テスト用・架空」の印が付きます。公開前に管理画面からまとめて消してください。")
    created_at = models.DateTimeField("作成日時", default=timezone.now, db_index=True)
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        verbose_name = "募集・告知"
        verbose_name_plural = "募集・告知"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()}: {self.title}"

    def save(self, *args, **kwargs):
        if not self.expires_at:
            self.expires_at = (self.created_at or timezone.now()) + timedelta(days=self.DAYS)
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.nickname or "名無しさん"

    @property
    def is_sitter(self):
        return self.kind in self.SITTER_KINDS

    @property
    def is_active(self):
        return self.status == Status.PUBLISHED and self.expires_at > timezone.now()

    @property
    def days_left(self):
        return max(0, (self.expires_at - timezone.now()).days)


class BoardProfile(models.Model):
    """掲示板のプロフィール (住んでいる地域・ひとこと)。ニックネームは Yapp 共通。"""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chie_profile")
    region = models.CharField("住んでいる地域", max_length=30, choices=BOARD_REGION_CHOICES, blank=True)
    intro = models.CharField("ひとこと", max_length=160, blank=True)

    class AvatarKind(models.TextChoices):
        LETTER = "letter", "名前の1文字"
        ILLUST = "illust", "イラスト"
        PHOTO = "photo", "写真"

    avatar_kind = models.CharField("アイコン", max_length=10, choices=AvatarKind.choices, default=AvatarKind.LETTER)
    avatar_parts = models.JSONField("イラストの組み合わせ", default=dict, blank=True)
    photo_url = models.URLField("プロフィール写真", max_length=500, blank=True)
    rules_agreed_at = models.DateTimeField("ルールに同意した日時", null=True, blank=True)
    is_guest = models.BooleanField("登録なしで書きこんだ人", default=False, help_text="ID・パスワードを決めずに書きこんだ人 (この端末だけでログイン中)")
    guest_token = models.UUIDField("事前アンケートの端末の目印", null=True, blank=True, db_index=True, help_text="事前アンケートに答えた端末で開くと、自動でこのアカウントになる")
    email_answer = models.BooleanField("回答がついたらメールで知らせる", default=False)

    class PushFrequency(models.TextChoices):
        INSTANT = "instant", "すぐに知らせる"
        DAILY = "daily", "1日1回まとめて（夜7時）"
        OFF = "off", "プッシュ通知はしない"

    push_frequency = models.CharField("プッシュ通知の頻度", max_length=10, choices=PushFrequency.choices, default=PushFrequency.INSTANT)
    push_answer = models.BooleanField("自分の質問・知りたい質問に答えがついたとき", default=True)
    push_reply = models.BooleanField("つぶやきに返信があったとき", default=True)
    push_stamp = models.BooleanField("スタンプが押されたとき", default=False)
    push_talk = models.BooleanField("2人だけのやりとりにメッセージが来たとき", default=True)
    daily_popup = models.BooleanField("開いたときの「今日のひとこと」を出す", default=True)
    daily_charm = models.BooleanField("今日のひとこと: お守り占い", default=True)
    daily_word = models.BooleanField("今日のひとこと: スイスドイツ語", default=True)
    daily_trivia = models.BooleanField("今日のひとこと: 豆知識", default=True)
    daily_poll = models.BooleanField("今日のひとこと: アンケート", default=True)
    nickname_changes = models.PositiveSmallIntegerField("ニックネームを変えた回数", default=0)
    nickname_changed_at = models.DateTimeField("ニックネームを最後に変えた日時", null=True, blank=True)

    # ニックネームを変えられる間隔: 1回目はいつでも、2回目は24時間後、3回目からは1週間後
    NICKNAME_WAITS = [timedelta(0), timedelta(hours=24), timedelta(days=7)]

    def next_nickname_change(self):
        """次にニックネームを変えられる日時 (いつでも変えられるなら None)"""

        if not self.nickname_changed_at:
            return None
        wait = self.NICKNAME_WAITS[min(self.nickname_changes, len(self.NICKNAME_WAITS) - 1)]
        when = self.nickname_changed_at + wait
        return when if when > timezone.now() else None

    class Color(models.TextChoices):
        CLASSIC = "classic", "スイスレッド"
        SAKURA = "sakura", "さくら"
        MINT = "mint", "ミント"
        LAKE = "lake", "レマン湖"
        LAVENDER = "lavender", "ラベンダー"
        LEMON = "lemon", "レモン"

    color = models.CharField("着せかえの色", max_length=20, choices=Color.choices, default=Color.CLASSIC)
    color_auto = models.BooleanField("12時間ごとに色を変える", default=False)

    class Pattern(models.TextChoices):
        NONE = "", "模様なし"
        ASANOHA = "asanoha", "麻の葉"
        SEIGAIHA = "seigaiha", "青海波"
        ICHIMATSU = "ichimatsu", "市松"
        SHIPPO = "shippo", "七宝"
        YAGASURI = "yagasuri", "矢絣"
        KIKKO = "kikko", "亀甲"
        UROKO = "uroko", "鱗"
        KAGOME = "kagome", "籠目"
        HISHI = "hishi", "菱"
        SAKURA = "sakura", "桜"

    pattern = models.CharField("着せかえの模様", max_length=20, choices=Pattern.choices, default="", blank=True)
    pattern_auto = models.BooleanField("12時間ごとに模様を変える", default=False)
    tab_menu = models.CharField(
        "スマホ下のメニュー",
        max_length=60,
        blank=True,
        help_text="HOME のとなりに並べる3つ (左から順に、カンマ区切り)。空ならいつもの 質問・アンケート・つぶやき",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "プロフィール"
        verbose_name_plural = "プロフィール"

    def __str__(self):
        return str(self.user)


class Notification(models.Model):
    """右上の🔔に出るお知らせ"""

    class Kind(models.TextChoices):
        ANSWER = "answer", "答え"
        REPLY = "reply", "返信"
        TALK = "talk", "やりとり"
        CHOSEN = "chosen", "相手に決まった"
        STAMP = "stamp", "スタンプ"
        WEEK = "week", "今週のありがとう"
        BEST = "best", "ベストアンサー"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chie_notifications")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    text = models.CharField(max_length=200)
    url = models.CharField(max_length=300)
    actor = models.CharField(max_length=30, blank=True)
    read_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        verbose_name = "お知らせ"
        verbose_name_plural = "お知らせ"
        ordering = ["-created_at"]


class ItemRequest(models.Model):
    """
    品物への「ほしい」「借りたい」など、または告知への問い合わせ。
    出した人と送った人の2人だけのやりとりになる。item か notice のどちらか。
    """

    item = models.ForeignKey(Item, verbose_name="品物", on_delete=models.CASCADE, related_name="requests", null=True, blank=True)
    notice = models.ForeignKey(Notice, verbose_name="告知", on_delete=models.CASCADE, related_name="requests", null=True, blank=True)
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="送った人", on_delete=models.CASCADE, related_name="chie_requests")
    nickname = models.CharField("ニックネーム", max_length=30, blank=True)
    is_chosen = models.BooleanField("相手に決まった", default=False)
    owner_read_at = models.DateTimeField(null=True, blank=True)
    requester_read_at = models.DateTimeField(null=True, blank=True)
    last_message_at = models.DateTimeField(default=timezone.now, db_index=True)
    created_at = models.DateTimeField("作成日時", auto_now_add=True)

    class Meta:
        verbose_name = "やりとり"
        verbose_name_plural = "やりとり"
        ordering = ["-last_message_at"]
        constraints = [
            models.UniqueConstraint(fields=["item", "requester"], name="chie_request_once"),
            models.UniqueConstraint(fields=["notice", "requester"], name="chie_notice_request_once"),
        ]

    def __str__(self):
        return f"{self.subject.title} ← {self.display_name}"

    @property
    def subject(self):
        return self.item if self.item_id else self.notice

    @property
    def owner_id(self):
        return self.subject.owner_id

    @property
    def display_name(self):
        return self.nickname or "名無しさん"

    def is_member(self, user):
        return user.is_authenticated and user.pk in (self.requester_id, self.owner_id)

    def other_name(self, user):
        return self.subject.display_name if user.pk == self.requester_id else self.display_name

    def unread_for(self, user):
        read_at = self.requester_read_at if user.pk == self.requester_id else self.owner_read_at
        return read_at is None or read_at < self.last_message_at


class Message(models.Model):

    request = models.ForeignKey(ItemRequest, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chie_messages")
    body = models.TextField("メッセージ")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "メッセージ"
        verbose_name_plural = "メッセージ"
        ordering = ["created_at"]


class Contact(models.Model):
    """運営へのお問い合わせ (広告・掲示板について・そのほか)。管理画面で見る。"""

    class Kind(models.TextChoices):
        AD = "ad", "広告を出したい"
        BOARD = "board", "掲示板について（不具合・ご要望）"
        OTHER = "other", "そのほか"

    kind = models.CharField("種類", max_length=20, choices=Kind.choices, default=Kind.BOARD)
    message = models.TextField("内容")
    email = models.EmailField("返信先メール", blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="送った人", on_delete=models.SET_NULL, null=True, blank=True)
    handled = models.BooleanField("対応済み", default=False)
    created_at = models.DateTimeField("送った日時", auto_now_add=True)

    class Meta:
        verbose_name = "お問い合わせ"
        verbose_name_plural = "お問い合わせ"
        ordering = ["-created_at"]

    def __str__(self):
        return self.message[:40]


class Report(models.Model):
    """通報 (質問・答え・品物)。運営が管理画面で見る。"""

    target = models.CharField("対象", max_length=20)  # question / answer / item / post / reply / notice
    target_id = models.PositiveIntegerField("対象ID")
    reason = models.TextField("理由", blank=True)
    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="通報した人", on_delete=models.SET_NULL, null=True, blank=True)
    handled = models.BooleanField("対応済み", default=False)
    created_at = models.DateTimeField("作成日時", auto_now_add=True)

    class Meta:
        verbose_name = "通報"
        verbose_name_plural = "通報"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.target} #{self.target_id}"


# つぶやきBot (key は変えない: データに残るため)
BOTS = [
    ("swiss", "🇨🇭", "スイスを知ろうBot"),
    ("washoku", "🍱", "スイスで和食Bot"),
    ("outings", "🏔️", "おでかけBot"),
    ("news", "📰", "SwissNews Bot"),
]
BOT_CHOICES = [(key, name) for key, _, name in BOTS]
BOT_EMOJI = {key: emoji for key, emoji, _ in BOTS}
BOT_NAMES = {key: name for key, _, name in BOTS}


class Post(models.Model):
    """つぶやき。テーマと地域のタグを付けると、あとから検索で見つかる。"""

    bot = models.CharField("Bot", max_length=10, choices=BOT_CHOICES, blank=True, db_index=True, help_text="Botのつぶやきのときだけ")
    bot_tag = models.CharField("Botのラベル", max_length=40, blank=True, help_text="例: 🏰 歴史")
    title = models.CharField("見出し", max_length=120, blank=True, help_text="Botのつぶやきの太字の1行目")
    links = models.JSONField("リンク", default=list, blank=True, help_text="Botのつぶやきの下に出すリンク [{\"label\": …, \"url\": …}]")
    body = models.TextField("つぶやき")
    home_pick = models.BooleanField("HOMEの注目に出す", default=False, help_text="オンにすると、HOMEの「今週の注目」に先に出ます。")
    photo_url = models.URLField("写真", max_length=500, blank=True)
    theme = models.CharField("テーマ", max_length=20, choices=THEME_CHOICES, blank=True)
    region = models.CharField("地域", max_length=30, choices=BOARD_REGION_CHOICES, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="投稿者", on_delete=models.CASCADE, related_name="chie_posts")
    nickname = models.CharField("ニックネーム", max_length=30, blank=True)
    status = models.CharField("ステータス", max_length=20, choices=Status.choices, default=Status.PUBLISHED, db_index=True)
    edited_at = models.DateTimeField("編集した日時", null=True, blank=True)
    created_at = models.DateTimeField("作成日時", default=timezone.now, db_index=True)

    class Meta:
        verbose_name = "つぶやき"
        verbose_name_plural = "つぶやき"
        ordering = ["-created_at"]

    def __str__(self):
        return (self.title or self.body)[:40]

    @property
    def display_name(self):
        return self.nickname or "名無しさん"

    @property
    def bot_emoji(self):
        return BOT_EMOJI.get(self.bot, "")


class BotPost(models.Model):
    """
    Botのつぶやきの予約。時間になると、掲示板が開かれたときにつぶやきになる。
    スイスを知ろうBotは文章を前もって入れておく。ほかのBotは文章を空にしておくと、
    投稿の時間にアプリのデータ (レシピ・おでかけ・ニュース) から自動で作る。
    """

    class State(models.TextChoices):
        WAITING = "waiting", "予約中"
        POSTED = "posted", "投稿済み"
        SKIPPED = "skipped", "見送り"

    bot = models.CharField("Bot", max_length=10, choices=BOT_CHOICES, db_index=True)
    publish_at = models.DateTimeField("投稿する日時", db_index=True)
    day = models.PositiveSmallIntegerField("何日目", null=True, blank=True)
    theme = models.CharField("テーマ", max_length=30, blank=True, help_text="例: 🏰 歴史")
    title = models.CharField("見出し", max_length=120, blank=True)
    body = models.TextField("本文", blank=True, help_text="空のときは、投稿の時間に自動で作ります (和食・おでかけ・ニュース)")
    source_url = models.URLField("出典", max_length=500, blank=True)
    is_active = models.BooleanField("投稿する", default=True, help_text="オフにすると、この予約は投稿しません")
    state = models.CharField("状態", max_length=10, choices=State.choices, default=State.WAITING, db_index=True)
    ref = models.CharField("使ったデータ", max_length=40, blank=True, help_text="自動で作ったときの元データ (例 recipe:12)")
    note = models.CharField("メモ", max_length=200, blank=True)
    post = models.ForeignKey(Post, verbose_name="つぶやき", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        verbose_name = "Botの予約つぶやき"
        verbose_name_plural = "Botの予約つぶやき"
        ordering = ["publish_at", "pk"]

    def __str__(self):
        return f"{BOT_NAMES.get(self.bot, self.bot)} {self.publish_at:%m/%d %H:%M}"


class PostReply(models.Model):

    post = models.ForeignKey(Post, verbose_name="つぶやき", on_delete=models.CASCADE, related_name="replies")
    body = models.TextField("返信")
    photo_url = models.URLField("写真", max_length=500, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="投稿者", on_delete=models.CASCADE, related_name="chie_post_replies")
    nickname = models.CharField("ニックネーム", max_length=30, blank=True)
    status = models.CharField("ステータス", max_length=20, choices=Status.choices, default=Status.PUBLISHED, db_index=True)
    edited_at = models.DateTimeField("編集した日時", null=True, blank=True)
    created_at = models.DateTimeField("作成日時", default=timezone.now)

    class Meta:
        verbose_name = "つぶやきへの返信"
        verbose_name_plural = "つぶやきへの返信"
        ordering = ["created_at"]

    def __str__(self):
        return self.body[:40]

    @property
    def display_name(self):
        return self.nickname or "名無しさん"


# スタンプ (つぶやき・返信・回答に押せる)。key は変えない (データに残るため)
STAMPS = [
    ("helpful", "💡", "役に立った"),
    ("like", "👍", "いいね"),
    ("thanks", "🙏", "ありがとう"),
    ("agree", "🤝", "わかる"),
    ("laugh", "😂", "笑った"),
    ("cheer", "📣", "応援してる"),
]
STAMP_CHOICES = [(key, f"{emoji} {label}") for key, emoji, label in STAMPS]


class Reaction(models.Model):
    """スタンプ。1人が同じものに同じスタンプを押せるのは1回 (違うスタンプは複数OK)"""

    class Target(models.TextChoices):
        POST = "post", "つぶやき"
        REPLY = "reply", "返信"
        ANSWER = "answer", "回答"

    target = models.CharField(max_length=10, choices=Target.choices)
    target_id = models.PositiveIntegerField()
    stamp = models.CharField(max_length=20, choices=STAMP_CHOICES)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chie_reactions")
    target_author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True, related_name="chie_reactions_received"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "スタンプ"
        verbose_name_plural = "スタンプ"
        indexes = [models.Index(fields=["target", "target_id"])]
        constraints = [
            models.UniqueConstraint(fields=["target", "target_id", "user", "stamp"], name="chie_reaction_once"),
        ]


class PopupNotice(models.Model):
    """お知らせのポップアップ (2026-11-24 Taro: 新しい機能などを知らせる)。
    いちばん新しい「出す」ものを、次に掲示板を開いたときに1回だけ (端末ごと)。はじめての人は事前アンケートのお礼のすぐあと"""

    title = models.CharField("タイトル", max_length=60)
    body = models.TextField("本文", help_text="空行で区切ると段落になり、各段落の1行目が太字の見出しになります。")
    link_url = models.CharField("ボタンのリンク先", max_length=300, blank=True, help_text="例: /swiss-board/polls/ (空ならボタンなし)")
    link_label = models.CharField("ボタンの文字", max_length=30, blank=True)
    is_active = models.BooleanField("出す", default=True)
    show_until = models.DateTimeField("いつまで出すか", null=True, blank=True, help_text="空なら、ずっと (はじめて来た人にも出ます)")
    created_at = models.DateTimeField("作成日時", default=timezone.now)

    class Meta:
        verbose_name = "お知らせポップアップ"
        verbose_name_plural = "お知らせポップアップ"
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        return self.title

    @property
    def blocks(self):
        rows = []
        for part in self.body.replace("\r\n", "\n").split("\n\n"):
            lines = [line for line in part.strip().split("\n") if line.strip()]
            if lines:
                rows.append({"head": lines[0] if len(lines) > 1 else "", "text": "\n".join(lines[1:]) if len(lines) > 1 else lines[0]})
        return rows

    @classmethod
    def current(cls):
        now = timezone.now()
        return (
            cls.objects.filter(is_active=True, created_at__lte=now)
            .filter(models.Q(show_until__isnull=True) | models.Q(show_until__gt=now))
            .first()
        )


# アンケートは1週間で締め切り (2026-11-24 Taro)。締め切ったあとも答えられ、結果も変わる
POLL_OPEN_DAYS = 7


class Poll(models.Model):
    """アンケート (2026-11-24 Taro: 誰でも作れる。運営のものは公開日時を予約して火・金に出す)"""

    question = models.CharField("質問", max_length=120)
    is_active = models.BooleanField("公開する", default=True, help_text="オフにすると、どこにも出ません。")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="作った人",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="chie_polls",
        help_text="空なら「運営」",
    )
    nickname = models.CharField("ニックネーム", max_length=30, blank=True)
    is_anonymous = models.BooleanField("匿名", default=False)
    publish_at = models.DateTimeField("公開日時", default=timezone.now, db_index=True, help_text="この日時から出ます (予約できます)。1週間後に締め切り。")
    created_at = models.DateTimeField("作成日時", default=timezone.now)

    class Meta:
        verbose_name = "アンケート"
        verbose_name_plural = "アンケート"
        ordering = ["-publish_at", "-pk"]

    def __str__(self):
        return self.question

    @property
    def closes_at(self):
        return self.publish_at + timedelta(days=POLL_OPEN_DAYS)

    @property
    def is_open(self):
        return timezone.now() < self.closes_at

    @property
    def display_name(self):
        if self.author_id is None or self.author.is_staff:
            return "運営"
        if self.is_anonymous:
            return "匿名さん"
        return self.nickname or "名無しさん"


class PollChoice(models.Model):

    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="choices")
    label = models.CharField("選択肢", max_length=60)
    order = models.PositiveSmallIntegerField("並び順", default=0)

    class Meta:
        verbose_name = "選択肢"
        verbose_name_plural = "選択肢"
        ordering = ["order", "pk"]

    def __str__(self):
        return self.label


class PollVote(models.Model):
    """1つのアンケートに1票。ログインしていない人はブラウザごと (cookie)"""

    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name="votes")
    choice = models.ForeignKey(PollChoice, on_delete=models.CASCADE, related_name="votes")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    voter_key = models.CharField(max_length=40, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "アンケートの票"
        verbose_name_plural = "アンケートの票"


class Sponsor(models.Model):
    """HOME の広告枠 (運営が管理画面で入れる)。期間中のものから1つ出す"""

    name = models.CharField("広告主", max_length=80)
    title = models.CharField("見出し", max_length=80)
    text = models.CharField("ひとこと", max_length=160, blank=True)
    link = models.URLField("リンク先", max_length=500)
    image_url = models.URLField("画像のURL", max_length=500, blank=True)
    starts_on = models.DateField("開始日", default=timezone.localdate)
    ends_on = models.DateField("終了日", null=True, blank=True)
    is_active = models.BooleanField("出す", default=True)
    clicks = models.PositiveIntegerField("クリック数", default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "広告枠"
        verbose_name_plural = "広告枠"
        ordering = ["-starts_on"]

    def __str__(self):
        return f"{self.name}: {self.title}"


class PushDevice(models.Model):
    """プッシュ通知を受け取る端末 (Service Worker と鍵は Swiss News・和食と共通)"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="chie_push_devices")
    endpoint = models.TextField(unique=True)
    p256dh = models.TextField()
    auth = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "プッシュ通知の端末"
        verbose_name_plural = "プッシュ通知の端末"


class Column(models.Model):
    """コラム・リンク集 (2026-12-13 Taro): Q&A では答えが集まりにくい、暮らしの基本をまとめる。
    いまは運営だけが見られる (掲示板の設定「コラムをみんなに見せる」で公開)。
    本文の書き方: 空行で段落、「## 」で始まる行は見出し、「- 」で始まる行は箇条書き。URL は自動でリンクになる"""

    class Category(models.TextChoices):
        HOME = "home", "住まい・暮らし"
        HEALTH = "health", "病院・健康"
        TRANSPORT = "transport", "電車・旅行"
        MONEY = "money", "お金・手続き"
        PEOPLE = "people", "人とのつながり"
        SHOPPING = "shopping", "買いもの"
        CULTURE = "culture", "マナー・文化"

    class Kind(models.TextChoices):
        COLUMN = "column", "コラム"
        LINKS = "links", "リンク集"

    class Status(models.TextChoices):
        DRAFT = "draft", "下書き"
        PUBLISHED = "published", "公開"

    title = models.CharField("タイトル", max_length=120)
    category = models.CharField("カテゴリー", max_length=20, choices=Category.choices, default=Category.HOME)
    kind = models.CharField("種類", max_length=10, choices=Kind.choices, default=Kind.COLUMN)
    lead = models.CharField("ひとことの説明", max_length=200, blank=True, help_text="一覧に出る、1〜2行の説明")
    body = models.TextField(
        "本文",
        blank=True,
        help_text="空行で段落。「## 」で始まる行は見出し、「- 」で始まる行は箇条書き。URL は自動でリンクになります。",
    )
    status = models.CharField("状態", max_length=10, choices=Status.choices, default=Status.DRAFT)
    order = models.PositiveIntegerField("並び順", default=100, help_text="小さいほど上")
    checked_at = models.DateField("内容を確認した日", null=True, blank=True, help_text="ページに「◯年◯月時点の情報です」と出ます")
    created_at = models.DateTimeField("作成日時", auto_now_add=True)
    updated_at = models.DateTimeField("更新日時", auto_now=True)

    class Meta:
        verbose_name = "コラム・リンク集"
        verbose_name_plural = "コラム・リンク集"
        ordering = ["order", "-updated_at"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        from django.urls import reverse

        return reverse("chiebukuro:column", args=[self.pk])


class ColumnLink(models.Model):
    """コラムの参考リンク・リンク集の1行"""

    column = models.ForeignKey(Column, on_delete=models.CASCADE, related_name="links")
    title = models.CharField("リンクの名前", max_length=120)
    url = models.CharField(
        "URL",
        max_length=500,
        help_text="https:// から始まる URL。Yapp の中のページなら /washoku/stores/ のように / から始めても OK",
        validators=[RegexValidator(r"^(https?://|/)", "https:// か / から始めてください。")],
    )
    note = models.CharField("ひとこと", max_length=200, blank=True)
    order = models.PositiveIntegerField("並び順", default=0)

    class Meta:
        verbose_name = "リンク"
        verbose_name_plural = "参考リンク"
        ordering = ["order", "pk"]

    def __str__(self):
        return self.title

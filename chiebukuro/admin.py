"""
スイス生活の知恵袋の管理画面。

- 掲示板の設定: 公開のオン・オフ、事前アンケートからの取り込みボタン
- 質問・答え・つぶやき・ゆずりあい・募集告知: 公開・非公開の切り替え
- 通報: 対応済みのチェック
- やりとり (2人だけのメッセージ) は、トラブルのときに確認できるよう読むだけ
"""

from datetime import timedelta

from django.contrib import admin, messages
from django.db.models import Count, Q
from django.shortcuts import redirect
from django.urls import path, reverse
from django.utils.html import format_html

from .models import (
    Column,
    ColumnLink,
    Answer,
    BoardSettings,
    Item,
    ItemRequest,
    Message,
    Notice,
    Poll,
    PopupNotice,
    PollChoice,
    BotPost,
    Post,
    PostReply,
    Question,
    Contact,
    Report,
    Sponsor,
    Status,
)
from .services import import_from_survey


@admin.register(BoardSettings)
class BoardSettingsAdmin(admin.ModelAdmin):

    list_display = ["__str__", "is_open", "hero_season", "columns_open", "release_start", "release_first", "release_per_day", "release_open_first", "release_open_per_day", "queued_count", "rules_updated_at", "updated_at"]
    list_editable = ["is_open", "hero_season", "columns_open", "release_start", "release_first", "release_per_day", "release_open_first", "release_open_per_day"]
    readonly_fields = ["preview_key"]
    list_display_links = ["__str__"]
    change_list_template = "admin/chiebukuro/boardsettings/change_list.html"

    @admin.display(description="公開待ちの質問")
    def queued_count(self, obj):
        from .models import QUEUED

        return Question.objects.filter(status=QUEUED).count()

    def has_add_permission(self, request):
        return not BoardSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


    def get_urls(self):
        return [
            path("import-survey/", self.admin_site.admin_view(self.import_survey), name="chiebukuro_import_survey"),
            path("preview-link/", self.admin_site.admin_view(self.preview_link), name="chiebukuro_preview_link"),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        settings_row = BoardSettings.current()
        link = ""
        if settings_row.preview_key:
            link = request.build_absolute_uri(reverse("chiebukuro:home")) + f"?preview={settings_row.preview_key}"
        extra_context = dict(extra_context or {}, preview_link=link)
        return super().changelist_view(request, extra_context)

    def preview_link(self, request):
        if request.method == "POST":
            BoardSettings.current().new_preview_key()
            messages.success(request, "先行公開のリンクを作りました。前のリンクは使えなくなりました。")
        return redirect(reverse("admin:chiebukuro_boardsettings_changelist"))

    def import_survey(self, request):
        if request.method == "POST":
            questions, answers = import_from_survey()
            messages.success(request, f"事前アンケートから、質問 {questions} 件・答え {answers} 件を取り込みました。")
        return redirect(reverse("admin:chiebukuro_boardsettings_changelist"))


class AnswerInline(admin.TabularInline):
    model = Answer
    extra = 0
    fields = ["body", "nickname", "status", "from_survey", "created_at"]
    readonly_fields = ["from_survey", "created_at"]
    show_change_link = True


@admin.action(description="投稿者を「Yapp編集部」にする")
def make_editorial(modeladmin, request, queryset):
    """選んだ投稿の投稿者を Yapp編集部 に変える (2026-11-23 Taro)。もとの投稿者は、その投稿を編集・削除できなくなる"""

    from .models import EDITORIAL_NAME
    from .services import editorial_user

    field = "owner" if any(f.name == "owner" for f in queryset.model._meta.fields) else "author"
    changes = {field: editorial_user(), "nickname": EDITORIAL_NAME}
    if queryset.model is Question:
        changes["is_anonymous"] = False
    count = queryset.update(**changes)
    modeladmin.message_user(request, f"{count}件の投稿者を「{EDITORIAL_NAME}」にしました。")


def set_status(modeladmin, request, queryset, status, label):
    count = queryset.update(status=status)
    modeladmin.message_user(request, f"{count}件を「{label}」にしました。")


class BestPendingFilter(admin.SimpleListFilter):
    """毎月1日に、前々月の末までの質問でベストアンサーが決まっていないものを運営が選ぶ (ルール)"""

    title = "ベストアンサー"
    parameter_name = "best_pending"

    def lookups(self, request, model_admin):
        return [("due", "運営が選ぶ番（前々月末までの質問・未決定）"), ("none", "未決定（すべて）")]

    def queryset(self, request, queryset):
        if self.value() not in ("due", "none"):
            return queryset
        import datetime

        from django.utils import timezone

        rows = queryset.filter(best_answer__isnull=True, answers__isnull=False).distinct()
        if self.value() == "due":
            today = timezone.localdate()
            first_prev = (today.replace(day=1) - datetime.timedelta(days=1)).replace(day=1)
            rows = rows.filter(created_at__date__lt=first_prev)
        return rows


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):

    list_display = ["short_body", "open_link", "theme", "region", "status", "release_rank", "release_open", "source", "nickname", "answer_count", "interest_count", "home_pick", "created_at"]
    list_display_links = ["short_body"]
    list_editable = ["theme", "region", "status", "release_rank", "home_pick"]
    list_filter = [BestPendingFilter, "status", "theme", "source", "region"]
    search_fields = ["body", "nickname", "author__username"]
    readonly_fields = ["source", "author", "survey_question_id", "last_answered_at", "updated_at"]
    inlines = [AnswerInline]
    actions = ["publish", "hide", make_editorial]
    list_per_page = 100

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(
            answers_total=Count("answers", filter=Q(answers__status=Status.PUBLISHED), distinct=True),
            interests_total=Count("interests", distinct=True),
        )

    @admin.display(description="ページ")
    def open_link(self, obj):
        from django.urls import reverse
        from django.utils.html import format_html

        return format_html('<a href="{}" target="_blank">開く</a>', reverse("chiebukuro:question", args=[obj.pk]))

    @admin.display(description="質問")
    def short_body(self, obj):
        return obj.body if len(obj.body) <= 50 else obj.body[:50] + "…"

    @admin.display(description="答え", ordering="answers_total")
    def answer_count(self, obj):
        return obj.answers_total

    @admin.display(description="知りたい", ordering="interests_total")
    def interest_count(self, obj):
        return obj.interests_total + obj.survey_interest_count

    @admin.action(description="公開する")
    def publish(self, request, queryset):
        set_status(self, request, queryset, Status.PUBLISHED, "公開")

    @admin.action(description="非公開にする")
    def hide(self, request, queryset):
        set_status(self, request, queryset, Status.HIDDEN, "非公開")


class UnhelpfulFilter(admin.SimpleListFilter):
    """「わかりません」「ありません」など、質問した人の役に立たなさそうな短い回答をまとめて確認する"""

    title = "役に立たないかも"
    parameter_name = "unhelpful"
    WORDS = ["わかりません", "分かりません", "わからない", "分からない", "ありません", "特にない", "とくにない", "特になし", "知らない", "知りません", "なし", "ない"]

    def lookups(self, request, model_admin):
        return [("yes", "短い回答・「わかりません」など")]

    def queryset(self, request, queryset):
        if self.value() != "yes":
            return queryset
        from django.db.models.functions import Length

        words = Q()
        for word in self.WORDS:
            words |= Q(body__icontains=word)
        return queryset.annotate(body_length=Length("body")).filter(Q(body_length__lte=12) | (words & Q(body_length__lte=40)))


@admin.register(Answer)
class AnswerAdmin(admin.ModelAdmin):

    list_display = ["short_body", "question", "nickname", "status", "from_survey", "is_staff", "unsure", "home_pick", "created_at"]
    list_editable = ["status", "is_staff", "home_pick"]
    list_filter = [UnhelpfulFilter, "status", "from_survey", "is_staff", "unsure"]
    search_fields = ["body", "nickname", "author__username"]
    readonly_fields = ["question", "author", "from_survey"]
    actions = ["publish", "hide", make_editorial]
    list_per_page = 100

    @admin.display(description="答え")
    def short_body(self, obj):
        return obj.body if len(obj.body) <= 50 else obj.body[:50] + "…"

    @admin.action(description="公開する")
    def publish(self, request, queryset):
        set_status(self, request, queryset, Status.PUBLISHED, "公開")

    @admin.action(description="非公開にする")
    def hide(self, request, queryset):
        set_status(self, request, queryset, Status.HIDDEN, "非公開")


@admin.register(Item)
class ItemAdmin(admin.ModelAdmin):

    list_display = ["title", "kind", "genre", "state", "status", "region", "nickname", "request_count", "created_at", "updated_at"]
    list_editable = ["status"]
    list_filter = ["kind", "genre", "state", "status", "region"]
    search_fields = ["title", "body", "nickname", "owner__username"]
    readonly_fields = ["owner"]
    actions = [make_editorial]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(requests_total=Count("requests"))

    @admin.display(description="やりとり", ordering="requests_total")
    def request_count(self, obj):
        return obj.requests_total


@admin.register(Notice)
class NoticeAdmin(admin.ModelAdmin):

    list_display = ["title", "kind", "is_pr", "status", "is_sample", "region", "nickname", "expires_at", "created_at"]
    list_editable = ["is_pr", "status"]
    list_filter = ["is_pr", "is_sample", "kind", "status", "region"]
    search_fields = ["title", "body", "nickname", "owner__username"]
    readonly_fields = ["owner"]
    actions = ["delete_samples", make_editorial]

    @admin.action(description="テスト用（架空）の告知をすべて消す（選んだものに関係なく）")
    def delete_samples(self, request, queryset):
        count, _ = Notice.objects.filter(is_sample=True).delete()
        self.message_user(request, f"テスト用の告知と、その問い合わせを消しました（{count}件）。")


class MessageInline(admin.TabularInline):
    model = Message
    extra = 0
    fields = ["sender", "body", "created_at"]
    readonly_fields = fields
    can_delete = False


@admin.register(ItemRequest)
class ItemRequestAdmin(admin.ModelAdmin):
    """トラブルの確認用 (読むだけ)"""

    list_display = ["__str__", "nickname", "is_chosen", "last_message_at"]
    list_filter = ["is_chosen"]
    search_fields = ["item__title", "notice__title", "nickname", "requester__username"]
    inlines = [MessageInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


class PostReplyInline(admin.TabularInline):
    model = PostReply
    extra = 0
    fields = ["body", "nickname", "status", "created_at"]
    readonly_fields = ["created_at"]


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):

    list_display = ["short_body", "theme", "region", "nickname", "status", "home_pick", "created_at"]
    list_editable = ["status", "home_pick"]
    list_filter = ["status", "bot", "theme", "region"]
    search_fields = ["body", "nickname", "author__username"]
    readonly_fields = ["author"]
    inlines = [PostReplyInline]
    actions = [make_editorial]

    @admin.display(description="つぶやき")
    def short_body(self, obj):
        return obj.body if len(obj.body) <= 50 else obj.body[:50] + "…"


@admin.register(PostReply)
class PostReplyAdmin(admin.ModelAdmin):
    """つぶやきへの返信 (投稿者を Yapp編集部 に変えるため)"""

    list_display = ["short_body", "post", "nickname", "status", "created_at"]
    list_filter = ["status"]
    search_fields = ["body", "nickname", "author__username"]
    readonly_fields = ["post", "author"]
    actions = [make_editorial]

    @admin.display(description="返信")
    def short_body(self, obj):
        return obj.body if len(obj.body) <= 50 else obj.body[:50] + "…"


@admin.register(BotPost)
class BotPostAdmin(admin.ModelAdmin):
    """Botの予約つぶやき。時間になると、掲示板が開かれたときに出ます。"""

    list_display = ["publish_at", "bot", "day", "theme", "short_title", "is_active", "state", "post_link", "note"]
    list_editable = ["is_active"]
    list_filter = ["state", "bot", "is_active"]
    search_fields = ["title", "body"]
    date_hierarchy = "publish_at"
    readonly_fields = ["state", "ref", "note", "post_link"]
    fields = ["bot", "publish_at", "day", "theme", "title", "body", "source_url", "is_active", "state", "post_link", "ref", "note"]
    actions = ["post_now", "back_to_waiting"]

    @admin.display(description="見出し")
    def short_title(self, obj):
        text = obj.title or obj.body or "（投稿の時間に自動で作ります）"
        return text if len(text) <= 40 else text[:40] + "…"

    @admin.display(description="つぶやき")
    def post_link(self, obj):
        if not obj.post_id:
            return "-"
        return format_html('<a href="{}">見る</a>', reverse("chiebukuro:post", args=[obj.post_id]))

    @admin.action(description="選んだ予約を今すぐ投稿する")
    def post_now(self, request, queryset):
        from django.utils import timezone

        from .bots import release_due

        now = timezone.now()
        queryset.filter(state=BotPost.State.WAITING).update(publish_at=now)
        count = release_due(now=now + timedelta(seconds=1), limit=50)
        self.message_user(request, f"{count}件を投稿しました。（データがないものは「見送り」になります）")

    @admin.action(description="選んだ予約を「予約中」にもどす（つぶやきは消えません）")
    def back_to_waiting(self, request, queryset):
        count = queryset.exclude(state=BotPost.State.WAITING).update(state=BotPost.State.WAITING, post=None, note="")
        self.message_user(request, f"{count}件を予約中にもどしました。")


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):

    list_display = ["created_at", "kind", "message", "email", "user", "handled"]
    list_editable = ["handled"]
    list_filter = ["handled", "kind"]


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):

    list_display = ["created_at", "target", "target_link", "reason", "reporter", "handled"]
    list_editable = ["handled"]
    list_filter = ["handled", "target"]

    @admin.display(description="対象")
    def target_link(self, obj):
        from django.utils.html import format_html

        names = {"question": "question", "answer": "answer", "item": "item", "post": "post", "notice": "notice"}
        if obj.target not in names:
            return obj.target_id
        url = reverse(f"admin:chiebukuro_{names[obj.target]}_change", args=[obj.target_id])
        return format_html('<a href="{}">#{} を開く</a>', url, obj.target_id)


class PollChoiceInline(admin.TabularInline):
    model = PollChoice
    extra = 4
    fields = ["label", "order", "vote_count"]
    readonly_fields = ["vote_count"]

    @admin.display(description="票")
    def vote_count(self, obj):
        return obj.votes.count() if obj.pk else ""


@admin.register(Poll)
class PollAdmin(admin.ModelAdmin):
    """アンケート。公開日時を先にすると予約になり、その日時から1週間「回答募集中」。作った人が空なら「運営」"""

    list_display = ["question", "is_active", "publish_at", "poll_state", "poll_by", "vote_total"]
    list_editable = ["is_active"]
    list_filter = ["is_active"]
    search_fields = ["question"]
    raw_id_fields = ["author"]
    fields = ["question", "is_active", "publish_at", "author", "nickname", "is_anonymous"]
    inlines = [PollChoiceInline]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("author").annotate(votes_total=Count("votes"))

    @admin.display(description="状態")
    def poll_state(self, obj):
        from django.utils import timezone

        if obj.publish_at > timezone.now():
            return "予約"
        return "回答募集中" if obj.is_open else "締め切り"

    @admin.display(description="作った人")
    def poll_by(self, obj):
        return obj.display_name

    @admin.display(description="回答数", ordering="votes_total")
    def vote_total(self, obj):
        return obj.votes_total


@admin.register(Sponsor)
class SponsorAdmin(admin.ModelAdmin):
    """HOME の広告枠。期間中のものが、日ごとに順番に出ます"""

    list_display = ["name", "title", "starts_on", "ends_on", "is_active", "clicks"]
    list_editable = ["is_active"]
    readonly_fields = ["clicks"]


@admin.register(PopupNotice)
class PopupNoticeAdmin(admin.ModelAdmin):
    """お知らせのポップアップ。「出す」になっているいちばん新しいものを、次に掲示板を開いたときに1回だけ出します (端末ごと)。
    はじめて来た人には、事前アンケートのお礼のすぐあとに出ます。新しく作ると、もう見た人にもまた出ます"""

    list_display = ["title", "is_active", "show_until", "created_at"]
    list_editable = ["is_active"]
    fields = ["title", "body", "link_url", "link_label", "is_active", "show_until", "created_at"]


class ColumnLinkInline(admin.TabularInline):
    model = ColumnLink
    extra = 2
    fields = ["title", "url", "note", "order"]


@admin.register(Column)
class ColumnAdmin(admin.ModelAdmin):
    """コラム・リンク集 (2026-12-13)。「掲示板の設定」の「コラムをみんなに見せる」がオフの間は、運営だけが見られます"""

    list_display = ["title", "category", "kind", "status", "order", "checked_at", "updated_at"]
    list_editable = ["status", "order"]
    list_filter = ["status", "category", "kind"]
    search_fields = ["title", "lead", "body"]
    fields = ["title", "category", "kind", "lead", "body", "status", "order", "checked_at"]
    inlines = [ColumnLinkInline]
    view_on_site = True

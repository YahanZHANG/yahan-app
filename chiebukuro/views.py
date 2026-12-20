"""
スイス生活の知恵袋 (掲示板) の画面。

メニュー: HOME・つぶやき・質問・ゆずりあい・募集告知 (+ 右上に🔔とマイページ)
読むのはだれでも (公開前は運営だけ)。書く・押すにはログインが必要。
"""

import logging
from datetime import date, timedelta
from functools import wraps

from django.conf import settings as django_settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import avatar as avatar_art
from .japan_calendar import JST as JAPAN_TZ
from .daily import past_cards, today_card
from .events import day_events
from .japan_calendar import moon_path, today_info
from .models import (
    Column,
    BOARD_REGION_CHOICES,
    THEME_CHOICES,
    Answer,
    BoardProfile,
    BoardSettings,
    Genre,
    Interest,
    Item,
    ItemRequest,
    Message,
    Notice,
    Notification,
    STAMPS,
    Poll,
    PopupNotice,
    PollChoice,
    PollVote,
    BOT_CHOICES,
    Post,
    PostReply,
    Contact,
    PushDevice,
    Question,
    Reaction,
    Report,
    Sponsor,
    Status,
    Thanks,
)
from .guests import guest_fields, is_guest, name_idea, sign_in_guest, silent_login
from .services import (
    home_questions,
    question_examples,
    survey_share_voices,
    attach_stamps,
    received_thanks,
    rename_member_content,
    new_questions,
    questions_to_ask,
    release_survey_questions,
    best_answers,
    home_polls,
    my_votes,
    open_polls,
    poll_pop_candidates,
    poll_result,
    visible_polls,
    weekend_outings,
    featured_this_week,
    give_items_with_photo,
    news_headlines,
    today_in_switzerland,
    notify,
    question_list,
    short,
    unread_notifications,
    user_nickname,
    waiting_questions,
)


logger = logging.getLogger(__name__)

QUESTION_MAX_LENGTH = 200
ANSWER_MAX_LENGTH = 2000
POST_MAX_LENGTH = 500
MESSAGE_MAX_LENGTH = 1000
ITEM_TITLE_MAX_LENGTH = 80
ITEM_BODY_MAX_LENGTH = 1000
NOTICE_BODY_MAX_LENGTH = 1500
PER_PAGE = 20
POSTS_PER_PAGE = 30

THEME_LABELS = dict(THEME_CHOICES)
REGION_LABELS = dict(BOARD_REGION_CHOICES)

# テーマの並び (「その他」は最後)
THEME_ORDER = [value for value, _ in THEME_CHOICES if value != "other"] + ["other"]
THEMES = [(value, THEME_LABELS[value]) for value in THEME_ORDER]


# =========================================================
# 共通
# =========================================================

def board_open(view):
    """公開前は、運営 (スタッフ) だけが見られる"""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not can_preview(request):
            return render(request, "chiebukuro/closed.html", status=200)
        silent_login(request)
        release_due_questions()
        return view(request, *args, **kwargs)

    return wrapper


def release_due_questions():
    """アンケートの質問の小出し (毎日ふえる分)。見られたときに、1分に1回だけ確かめる"""

    from django.core.cache import cache

    if cache.add("chie-release-check", 1, 60):
        try:
            release_survey_questions()
        except Exception:
            pass
        try:
            from .bots import release_due

            release_due()
        except Exception:
            pass


PREVIEW_SESSION_KEY = "chiebukuro_preview"


def can_preview(request):
    """
    公開中ならだれでも。公開前は、運営と、先行公開のリンク (?preview=鍵) を開いた人だけ。
    リンクの鍵はセッションに覚えるので、2回目からは鍵なしの URL でも見られる。
    """

    settings_row = BoardSettings.current()
    if settings_row.is_open or request.user.is_staff:
        return True
    key = settings_row.preview_key
    if not key:
        return False
    if request.GET.get("preview") == key:
        request.session[PREVIEW_SESSION_KEY] = key
    if request.session.get(PREVIEW_SESSION_KEY) == key:
        request.board_preview = True
        return True
    return False


def clean_choice(value, choices):
    return value if value in dict(choices) else ""


def login_url(request):
    return f"{reverse('login')}?next={request.get_full_path()}"


def safe_next(request, fallback):
    next_url = request.POST.get("next") or ""
    if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
        return next_url
    return fallback


def current_region(request):
    """
    見ている地域。?region= で選ぶと、ほかのページでも同じ地域のまま。
    まだ選んでいなければ、プロフィールの「住んでいる地域」。空 = スイス全体。
    """

    if "region" in request.GET:
        region = clean_choice(request.GET.get("region", ""), BOARD_REGION_CHOICES)
        request.session["cb_region"] = region
        return region
    if "cb_region" in request.session:
        return clean_choice(request.session["cb_region"], BOARD_REGION_CHOICES)
    if request.user.is_authenticated:
        profile = BoardProfile.objects.filter(user=request.user).first()
        if profile:
            return profile.region
    return ""


def by_region(queryset, region, field="region"):
    """その地域のものと、地域なし (スイス全体) のもの"""

    if not region:
        return queryset
    return queryset.filter(Q(**{field: region}) | Q(**{field: ""}))


# 右下の「＋」ボタン: いま見ているページに合わせて変わる
# 右下のボタンは、どのページでも「質問する」(2026-11-16 Taro: 質問がいちばん大事)
FAB = {tab: ("質問する", "chiebukuro:ask") for tab in ("home", "posts", "questions", "items", "lending", "daily", "me", "bell", "polls")}
# 募集・告知のページでは「告知する」(2026-11-23 Taro: PC で告知を出す入口がなかった)
FAB["notices"] = ("告知する", "chiebukuro:notice_new")
# 募集・告知は1人1日5件まで (2026-11-23 Taro: 1人1件は厳しすぎる)
NOTICES_PER_DAY = 5


def board_look(user):
    """着せかえ (色, 模様)。12時間ごとに変える設定なら、色を半日ごとに順番に"""

    if not user.is_authenticated:
        return "classic", ""
    row = BoardProfile.objects.filter(user=user).values("color", "color_auto", "pattern", "pattern_auto").first()
    if not row:
        return "classic", ""
    now = timezone.localtime()
    half_day = now.toordinal() * 2 + (1 if now.hour >= 12 else 0)
    color, pattern = row["color"], row["pattern"]
    if row["color_auto"]:
        colors = BoardProfile.Color.values
        color = colors[half_day % len(colors)]
    if row["pattern_auto"]:
        patterns = [value for value in BoardProfile.Pattern.values if value]
        pattern = patterns[half_day % len(patterns)]
    return color, pattern


def board_color(user):
    return board_look(user)[0]


# スマホ下のメニュー (2026-12-13 Taro): いちばん左は HOME で固定。となりの3つは、この6つから自分で選んで並べる。
# 選ばなかったものは「その他」に入る。ログイン中はプロフィール、ログインしていない人はクッキーに覚える
TAB_CHOICES = [
    ("questions", "質問", "questions", "chiebukuro:questions"),
    ("polls", "アンケート", "poll", "chiebukuro:polls"),
    ("posts", "つぶやき", "posts", "chiebukuro:posts"),
    ("items", "ゆずりあい", "items", "chiebukuro:items"),
    ("lending", "貸し借り", "swap", "chiebukuro:lending"),
    ("notices", "宣伝", "notices", "chiebukuro:notices"),
]
TAB_KEYS = [choice[0] for choice in TAB_CHOICES]
TAB_DEFAULT = ["questions", "polls", "posts"]
TAB_COOKIE = "cb_tabs"


def clean_tabs(value):
    """"questions,polls,posts" → ちがう3つのリスト。おかしな値ならいつもの3つ"""

    keys = list(dict.fromkeys(key for key in (value or "").split(",") if key in TAB_KEYS))
    return keys if len(keys) == 3 else list(TAB_DEFAULT)


def tab_keys(request):
    """この人の、HOME のとなりに並べる3つ"""

    if request.user.is_authenticated:
        saved = BoardProfile.objects.filter(user=request.user).values_list("tab_menu", flat=True).first()
        if saved:
            return clean_tabs(saved)
    return clean_tabs(request.COOKIES.get(TAB_COOKIE))


def tab_links(request, tab):
    """下のメニューに並べる3つと、「その他」に入る残り"""

    chosen = tab_keys(request)
    links = {
        key: {"key": key, "label": label, "icon": icon, "url": reverse(url_name), "on": key == tab}
        for key, label, icon, url_name in TAB_CHOICES
    }
    return [links[key] for key in chosen], [links[key] for key in TAB_KEYS if key not in chosen]


def board_context(request, tab, region=None):
    fab = FAB.get(tab)
    color, pattern = board_look(request.user)
    board = BoardSettings.current()
    tab_menu, more_menu = tab_links(request, tab)
    return {
        "tab_menu": tab_menu,
        "more_menu": more_menu,
        "more_on": tab == "columns" or any(link["on"] for link in more_menu),
        # 季節のデザイン (管理画面「掲示板の設定」。自動ならクリスマスは12/1〜12/26)。いまはクリスマスだけ見た目がある
        "board_season": board.season(timezone.localdate()),
        "board_color": color,
        "board_pattern": pattern,
        "tab": tab,
        "board_is_open": board.is_open,
        # コラム (2026-12-13): いまは運営だけ。「コラムをみんなに見せる」をオンにすると、みんなのメニューにも出る
        "show_columns": request.user.is_staff or board.columns_open,
        "board_columns_open": board.columns_open,
        "board_preview": getattr(request, "board_preview", False),
        "unread": unread_notifications(request.user),
        "fab_label": fab[0] if fab else "",
        "fab_url": reverse(fab[1]) if fab else "",
        "region": region or "",
        "region_label": REGION_LABELS.get(region or "", ""),
        "regions": BOARD_REGION_CHOICES,
        "stamp_list": STAMPS,
        "needs_rules": needs_rules(request.user),
        "is_guest": is_guest(request.user),
        "ask_examples": daily_ask_examples(),
        "popup_notice": PopupNotice.current(),
        "guest_name_ideas": "" if request.user.is_authenticated else "|".join(name_idea() for _ in range(12)),
        "claim_nudge": claim_nudge(request.user),
    }


def claim_nudge(user):
    """登録なしで書いた人に、少し時間をおいてから「パスワードを決めると登録完了」(_claim_nudge.html)"""

    if not getattr(user, "is_authenticated", False) or not is_guest(user):
        return ""
    if timezone.now() - user.date_joined < timedelta(minutes=10):
        return ""
    return user_nickname(user)


def answer_pop_question(user, region=""):
    """回答をお願いするポップアップ (_answerpop.html) の候補。
    まず回答がない (運営だけのものも) 質問、その次に回答が1〜2件の質問 (2026-11-18 Taro: スキップされたら、回答が少ないものも積極的に)。
    それぞれの中はランダム。どれを出すかは端末側で、スキップした質問を飛ばして選ぶ。自分の質問・自分が答えた質問は出さない"""

    import random

    rows = question_list(region=region).filter(member_answer_total__lte=2)
    if getattr(user, "is_authenticated", False):
        rows = rows.exclude(author=user).exclude(answers__author=user)
    rows = list(rows.order_by("-created_at")[:150])
    none = [row for row in rows if row.member_answer_total == 0]
    few = [row for row in rows if row.member_answer_total > 0]
    random.shuffle(none)
    random.shuffle(few)
    return [
        {"id": row.pk, "body": row.body[:160], "url": reverse("chiebukuro:question", args=[row.pk]), "answers": row.member_answer_total}
        for row in none[:40] + few[:40]
    ]

def daily_ask_examples():
    """質問のポップアップ (どのページにもある) の例。1日1回だけ作ってキャッシュ"""

    from django.core.cache import cache

    key = f"chie-ask-examples-{timezone.localdate():%Y%m%d}"
    examples = cache.get(key)
    if examples is None:
        examples = question_examples() or ASK_EXAMPLES
        cache.set(key, examples, 60 * 60 * 6)
    return examples


def needs_rules(user):
    """
    書きこむ前に、ルールの同意画面を出すか。
    "first" = まだ同意していない / "updated" = 同意のあとにルールが変わった / "" = 不要
    """
    if not user.is_authenticated:
        return ""
    agreed_at = BoardProfile.objects.filter(user=user).values_list("rules_agreed_at", flat=True).first()
    if not agreed_at:
        return "first"
    updated_at = BoardSettings.current().rules_updated_at
    if updated_at and agreed_at < updated_at:
        return "updated"
    return ""


def my_talks(user):
    return (
        ItemRequest.objects
        .filter(Q(requester=user) | Q(item__owner=user) | Q(notice__owner=user))
        .select_related("item", "notice")
        .order_by("-last_message_at")
    )


def upload_board_photo(uploaded_file, folder="items"):
    """写真を小さくして Cloudinary に保存 (和食・おでかけと同じ仕組み)"""

    from outings.services.user_event_cloudinary import upload_user_event_photo
    from outings.services.user_event_images import process_user_event_image

    processed = process_user_event_image(uploaded_file, max_size=1200, quality=78)
    return upload_user_event_photo(processed, folder=f"yapp/board/{folder}", filename="photo.webp")


PHOTO_ERROR = "写真を保存できませんでした。写真なしで送るか、別の写真を選んでください。"


def take_photo(request, folder):
    """フォームの写真 (任意) を保存して (URL, エラー) を返す。写真がなければ ("", "")"""

    photo = request.FILES.get("photo")
    if not photo:
        return "", ""
    try:
        return upload_board_photo(photo, folder), ""
    except (ValidationError, Exception):
        logger.exception("board photo upload failed")
        return "", PHOTO_ERROR


def annotate_posts(queryset):
    return queryset.annotate(
        reply_total=Count("replies", filter=Q(replies__status=Status.PUBLISHED), distinct=True),
    )


def mark_liked(posts, user):
    """つぶやきに押されたスタンプを付ける"""
    return attach_stamps(posts, "post", user)


def attach_first_replies(posts, limit=2):
    """つぶやき一覧で、最初の返信を少しだけ見せるため"""

    posts = list(posts)
    by_post = {post.pk: [] for post in posts}
    if by_post:
        replies = PostReply.objects.filter(post_id__in=by_post, status=Status.PUBLISHED).select_related("author").order_by("created_at", "pk")
        for reply in replies:
            if len(by_post[reply.post_id]) < limit:
                by_post[reply.post_id].append(reply)
    for post in posts:
        post.first_replies = by_post[post.pk]
    return posts


def active_notices():
    return Notice.objects.filter(status=Status.PUBLISHED, expires_at__gt=timezone.now())


def home_notices(region, limit=3):
    """HOME の宣伝: PR (運営が付けたもの、最大3件) を上に、その下に新着3件"""

    notices = by_region(active_notices().filter(is_sample=False), region)
    pr = list(notices.filter(is_pr=True).order_by("-created_at")[:limit])
    return pr + list(notices.filter(is_pr=False).order_by("-created_at")[:limit])


def open_items():
    return Item.objects.filter(status=Status.PUBLISHED).exclude(state=Item.State.DONE)


NEW_POP_DAYS = 7
NEW_POP_LIMIT = 8


def new_pop_rows(user, region):
    """新着のゆずりあい・宣伝のポップアップ (_newpop.html, 2026-12-19 Taro) の候補。
    この7日に出た、受付中のゆずりあい (貸し借りも) と掲載中の宣伝。自分のもの・テスト用は出さない。
    どれを出すかは端末側で、一度出したものは2度と出さない"""

    since = timezone.now() - timedelta(days=NEW_POP_DAYS)
    items = by_region(open_items().filter(state=Item.State.OPEN, created_at__gte=since), region)
    notices = by_region(active_notices().filter(is_sample=False, created_at__gte=since), region)
    if getattr(user, "is_authenticated", False):
        items = items.exclude(owner=user)
        notices = notices.exclude(owner=user)
    return {
        "items": list(items.order_by("-created_at")[:NEW_POP_LIMIT]),
        "notices": list(notices.order_by("-created_at")[:NEW_POP_LIMIT]),
    }


# =========================================================
# HOME: 各コーナーの新しいものを少しずつ
# =========================================================

VOTER_COOKIE = "cb_voter"
# 「今日のひとこと」のカード (BoardProfile の欄の名前)。この順に1枚ずつ出す
DAILY_CARDS = ["daily_charm", "daily_word", "daily_trivia"]


@board_open
def home(request):
    """
    HOME (2026-11-16 Taro: 知恵袋がいちばん前): 質問の4つの枠 (知りたい人が多い・回答が多い・新着・
    回答を待っている) → ゆずりあい → つぶやきの注目・アンケート・広告 → おでかけ・ニュースは最後。
    ポップアップ: その日1回目に開いたら「今日のひとこと」。質問のポップアップは自動では出さない (2026-12-13 Taro)。
    """

    import uuid

    region = current_region(request)
    voter_key = request.COOKIES.get(VOTER_COOKIE, "")
    sections = home_questions(region)
    daily_auto = set(DAILY_CARDS)
    if request.user.is_authenticated:
        profile = BoardProfile.objects.filter(user=request.user).first()
        if profile:
            daily_auto = {field for field in DAILY_CARDS if profile.daily_popup and getattr(profile, field)}
    daily = today_card(timezone.localdate(), str(request.user.pk) if request.user.is_authenticated else voter_key)

    response = render(
        request,
        "chiebukuro/home.html",
        {
            **board_context(request, "home", region),
            "daily": daily,
            "show_daily": bool(daily_auto),
            "daily_auto": daily_auto,
            "sections": sections,
            "examples": question_examples() or ASK_EXAMPLES,
            "answer_pop": answer_pop_question(request.user, region),
            # 回答募集中のアンケート (2026-11-24 Taro: HOME には2つ、まだ答えていないものはポップアップでも)
            "polls": home_polls(request, voter_key),
            "poll_pop": poll_pop_candidates(request, voter_key),
            # 新着のゆずりあい・宣伝 (2026-12-19 Taro: 新しいものは1回だけポップアップで)
            "new_pop": new_pop_rows(request.user, region),
            "outings": weekend_outings(limit=6) if django_settings.OUTINGS_PROMOTED else [],
            "featured": [card for card in featured_this_week() if card["kind"] != "question"],
            "gives": give_items_with_photo(region),
            "items": list(by_region(open_items(), region).order_by("-created_at")[:5]),
            # 宣伝 (2026-11-23 Taro: ゆずりあいの近くに)。運営が PR を付けたものはいつも上に
            "home_notices": home_notices(region),
            "headlines": news_headlines(),
            "login_url": login_url(request),
        },
    )
    if not voter_key and not request.user.is_authenticated:
        response.set_cookie(VOTER_COOKIE, uuid.uuid4().hex, max_age=400 * 86400, samesite="Lax")
    return response


SKY_BY_EMOJI = {"☀️": "clear", "🌤️": "partly", "⛅": "partly", "☁️": "cloudy", "🌫️": "cloudy",
                "🌦️": "rain", "🌧️": "rain", "⛈️": "rain", "🌨️": "snow", "❄️": "snow"}


def sky_for(weather):
    """HOME の景色の空: clear / cloudy / rain / snow"""
    return SKY_BY_EMOJI.get((weather or {}).get("emoji", ""), "clear")


def hero_time():
    """HOME の景色の時間: 朝 (6-9時)・昼・夕方 (16-18時、冬は早い)・夜"""
    hour = timezone.localtime().hour
    if 6 <= hour < 9:
        return "morning"
    if 9 <= hour < 16:
        return "day"
    if 16 <= hour < 18:
        return "evening"
    return "night"


def nearest_region(lat, lon):
    """現在地にいちばん近い地域 (天気を出す地域の中から)"""

    from news.services.info_bar import REGION_COORDS

    import math

    def distance(item):
        _, (rlat, rlon) = item
        return (rlat - lat) ** 2 + ((rlon - lon) * math.cos(math.radians(lat))) ** 2

    slug, coords = min(REGION_COORDS.items(), key=distance)
    # スイスの外 (だいたい 150km 以上離れている) なら使わない
    return slug if distance((slug, coords)) < 1.9 else ""


@board_open
def today_strip(request):
    """HOME の天気・為替。外のサービスに聞くので、ページとは別に読みこむ。
    ?lat=&lon= があれば (端末の現在地)、いちばん近い地域の天気"""

    region = current_region(request)
    here = ""
    try:
        lat, lon = float(request.GET["lat"]), float(request.GET["lon"])
        here = nearest_region(lat, lon)
    except (KeyError, ValueError):
        pass
    place_region = here or region
    info = today_in_switzerland(place_region)
    place = REGION_LABELS.get(place_region, "") or "チューリッヒ"
    return render(
        request,
        "chiebukuro/_today.html",
        {**info, "sky": sky_for(info.get("weather")), "place": place, "is_here": bool(here)},
    )


@board_open
def daily_list(request):
    """これまでの「今日のひとこと」(今日まで。明日からの分は見せない)"""

    person_key = str(request.user.pk) if request.user.is_authenticated else request.COOKIES.get(VOTER_COOKIE, "")
    return render(request, "chiebukuro/daily_list.html", {**board_context(request, "daily"), "cards": past_cards(timezone.localdate(), person_key)})


@login_required
@require_POST
def daily_off(request):
    """「今日のひとこと」をもう出さない (マイページの設定で戻せる)"""

    from django.http import JsonResponse

    BoardProfile.objects.update_or_create(user=request.user, defaults={"daily_popup": False})
    return JsonResponse({"ok": True})


@board_open
def fx_detail(request):
    """HOME の為替をタップしたとき: この30日の推移"""

    from .services import fx_history, sparkline

    history = fx_history()
    rows = []
    for code, label, unit, digits in (("JPY", "円", "円", 1), ("EUR", "ユーロ", "€", 3)):
        points = (history or {}).get(code) or []
        if len(points) < 2:
            continue
        first, last = points[0][1], points[-1][1]
        rows.append({
            "label": label, "unit": unit, "digits": digits,
            "line": sparkline(points),
            "first": first, "last": last, "since": "{}月{}日".format(*[int(part) for part in points[0][0].split("-")[1:]]),
            "change": round((last / first - 1) * 100, 1),
        })
    return render(request, "chiebukuro/_fx_detail.html", {"rows": rows})


def set_voter_cookie(request, response):
    """ログインしていない人が1人1票で答えられるように、ブラウザごとの印をつける"""

    import uuid

    if not request.user.is_authenticated and not request.COOKIES.get(VOTER_COOKIE):
        response.set_cookie(VOTER_COOKIE, uuid.uuid4().hex, max_age=400 * 86400, samesite="Lax")
    return response


@board_open
@require_POST
def poll_vote(request, pk):
    """アンケートに答える (ログインなしでも、ブラウザごとに1票)。答え直しもできる。締め切ったあとも答えられる"""

    from django.http import JsonResponse

    poll = get_object_or_404(visible_polls(), pk=pk)
    choice = poll.choices.filter(pk=request.POST.get("choice") or 0).first()
    voter_key = request.COOKIES.get(VOTER_COOKIE, "")
    if choice and (request.user.is_authenticated or voter_key):
        votes = PollVote.objects.filter(poll=poll)
        votes = votes.filter(user=request.user) if request.user.is_authenticated else votes.filter(user__isnull=True, voter_key=voter_key)
        vote = votes.first()
        if vote:
            vote.choice = choice
            vote.save(update_fields=["choice"])
        else:
            PollVote.objects.create(
                poll=poll,
                choice=choice,
                user=request.user if request.user.is_authenticated else None,
                voter_key="" if request.user.is_authenticated else voter_key[:40],
            )
    if request.headers.get("Accept", "").startswith("application/json"):
        # ポップアップから答えたとき: その場で結果を見せる
        poll_result(poll, choice.pk if choice else None)
        return JsonResponse({
            "total": poll.total,
            "rows": [{"label": row["choice"].label, "percent": row["percent"], "mine": row["mine"]} for row in poll.rows],
        })
    return redirect(safe_next(request, reverse("chiebukuro:polls")) + f"#poll{poll.pk}")


def with_results(request, polls):
    voter_key = request.COOKIES.get(VOTER_COOKIE, "")
    mine = my_votes(request, voter_key, [poll.pk for poll in polls])
    return [poll_result(poll, mine.get(poll.pk)) for poll in polls]


@board_open
def poll_list(request):
    """アンケートのページ: 回答募集中 / 締め切り (2026-11-24 Taro)"""

    view = "closed" if request.GET.get("view") == "closed" else "open"
    if view == "open":
        polls = list(open_polls())
    else:
        open_ids = open_polls().values_list("pk", flat=True)
        polls = list(visible_polls().exclude(pk__in=open_ids)[:60])
    response = render(
        request,
        "chiebukuro/polls.html",
        {**board_context(request, "polls"), "polls": with_results(request, polls), "view": view},
    )
    return set_voter_cookie(request, response)


@board_open
def poll_detail(request, pk):

    poll = get_object_or_404(visible_polls(), pk=pk)
    response = render(request, "chiebukuro/poll.html", {**board_context(request, "polls"), "poll": with_results(request, [poll])[0]})
    return set_voter_cookie(request, response)


# アンケートは1人1日3つまで
POLLS_PER_DAY = 3
POLL_CHOICES_MAX = 4


@board_open
def poll_new(request):
    """アンケートを作る (誰でも。ログインしていない人はゲストとして)。選択肢は2〜4つ"""

    question = ""
    labels = ["", "", "", ""]
    anonymous = False
    error = ""
    if request.method == "POST":
        question = (request.POST.get("question") or "").strip()[:120]
        labels = [(request.POST.get(f"choice{n}") or "").strip()[:60] for n in range(1, POLL_CHOICES_MAX + 1)]
        anonymous = request.POST.get("anonymous") == "1"
        filled = list(dict.fromkeys(label for label in labels if label))
        guest_name, guest_email, error = guest_fields(request)
        if error:
            pass
        elif not question:
            error = "質問を入力してください。"
        elif len(filled) < 2:
            error = "選択肢を2つ以上入れてください。"
        elif (
            request.user.is_authenticated
            and not request.user.is_staff
            and Poll.objects.filter(author=request.user, created_at__date=timezone.localdate()).count() >= POLLS_PER_DAY
        ):
            error = f"アンケートを作れるのは、1日{POLLS_PER_DAY}つまでです。また明日お願いします。"
        elif not request.user.is_authenticated and sign_in_guest(request, guest_name, guest_email) is None:
            error = GUEST_LIMIT_ERROR
        if not error:
            poll = Poll.objects.filter(author=request.user, question=question, created_at__date=timezone.localdate()).first()
            if poll is None:
                poll = Poll.objects.create(
                    question=question,
                    author=request.user,
                    nickname=user_nickname(request.user),
                    is_anonymous=anonymous,
                )
                for order, label in enumerate(filled):
                    PollChoice.objects.create(poll=poll, label=label, order=order)
                notify_staff(request, "新しいアンケート", question + "\n" + " / ".join(filled), reverse("admin:chiebukuro_poll_change", args=[poll.pk]))
            messages.success(request, "アンケートを出しました。")
            return redirect("chiebukuro:poll", pk=poll.pk)

    return render(
        request,
        "chiebukuro/poll_new.html",
        {
            **board_context(request, "polls"),
            "question": question,
            "labels": labels,
            "anonymous": anonymous,
            "error": error,
            "nickname": user_nickname(request.user),
        },
    )


def sponsor_click(request, pk):
    """広告のクリックを数えてから、広告主のページへ"""

    from django.db.models import F

    sponsor = get_object_or_404(Sponsor, pk=pk)
    Sponsor.objects.filter(pk=pk).update(clicks=F("clicks") + 1)
    return redirect(sponsor.link)


# =========================================================
# つぶやき
# =========================================================

@board_open
def post_list(request):
    """つぶやきだけのタイムライン。いちばん上で、すぐつぶやける。"""

    region = current_region(request)
    theme = clean_choice(request.GET.get("theme", ""), THEME_CHOICES)

    posts = by_region(Post.objects.filter(status=Status.PUBLISHED), region)
    if theme:
        posts = posts.filter(theme=theme)
    # Bot: ?bot=swiss でそのBotだけ。?bots=hide / show で、Botをかくすかどうかを覚える
    bot = clean_choice(request.GET.get("bot", ""), BOT_CHOICES)
    if request.GET.get("bots") in ("hide", "show"):
        request.session["cb_hide_bots"] = request.GET["bots"] == "hide"
    hide_bots = bool(request.session.get("cb_hide_bots")) and not bot
    if bot:
        posts = posts.filter(bot=bot)
    elif hide_bots:
        posts = posts.filter(bot="")
    page = Paginator(annotate_posts(posts).order_by("-created_at", "-pk"), POSTS_PER_PAGE).get_page(request.GET.get("page"))
    mark_liked(page.object_list, request.user)
    attach_first_replies(page.object_list)

    return render(
        request,
        "chiebukuro/posts.html",
        {
            **board_context(request, "posts", region),
            "page": page,
            "theme": theme,
            "themes": THEMES,
            "max_length": POST_MAX_LENGTH,
            "bot": bot,
            "bot_name": dict(BOT_CHOICES).get(bot, ""),
            "hide_bots": hide_bots,
        },
    )


@board_open
@login_required
def post_new(request):

    error = ""
    body = (request.POST.get("body") or "").strip() if request.method == "POST" else ""
    theme = clean_choice(request.POST.get("theme", "") if request.method == "POST" else request.GET.get("theme", ""), THEME_CHOICES)
    region = clean_choice(request.POST.get("post_region", ""), BOARD_REGION_CHOICES) if request.method == "POST" else current_region(request)

    if request.method == "POST":
        if not body:
            error = "つぶやく内容を入力してください。"
        elif len(body) > POST_MAX_LENGTH:
            error = f"つぶやきは{POST_MAX_LENGTH}文字までです。"
        else:
            recent = Post.objects.filter(author=request.user, body=body).first()
            photo_url, error = ("", "") if recent else take_photo(request, "posts")
        if not error:
            post = recent or Post.objects.create(
                body=body,
                theme=theme,
                region=region,
                photo_url=photo_url,
                author=request.user,
                nickname=user_nickname(request.user),
            )
            if recent is None:
                notify_staff(request, "新しいつぶやき", post.body, reverse("admin:chiebukuro_post_change", args=[post.pk]))
            return redirect("chiebukuro:posts")

    return render(
        request,
        "chiebukuro/post_form.html",
        {
            **board_context(request, "posts", current_region(request)),
            "body": body,
            "theme": theme,
            "post_region": region,
            "themes": THEMES,
            "error": error,
            "max_length": POST_MAX_LENGTH,
            "nickname": user_nickname(request.user),
        },
    )


@board_open
def post_detail(request, pk):

    post = get_object_or_404(Post.objects.select_related("author"), pk=pk)
    if post.status != Status.PUBLISHED and not request.user.is_staff:
        raise Http404

    if request.method == "POST":
        if not request.user.is_authenticated:
            return redirect(login_url(request))
        body = (request.POST.get("body") or "").strip()[:ANSWER_MAX_LENGTH]
        if body and not post.replies.filter(author=request.user, body=body).exists():
            photo_url, error = take_photo(request, "replies")
            if error:
                messages.error(request, error)
                return redirect(reverse("chiebukuro:post", args=[pk]) + "#replies")
            PostReply.objects.create(post=post, body=body, photo_url=photo_url, author=request.user, nickname=user_nickname(request.user))
            notify(
                post.author,
                Notification.Kind.REPLY,
                f"あなたのつぶやき「{short(post.body, 24)}」に返信がありました",
                reverse("chiebukuro:post", args=[pk]) + "#replies",
                actor=request.user,
            )
        return redirect(reverse("chiebukuro:post", args=[pk]) + "#replies")

    post.reply_total = post.replies.filter(status=Status.PUBLISHED).count()
    attach_stamps([post], "post", request.user)
    replies = attach_stamps(list(post.replies.filter(status=Status.PUBLISHED).select_related("author")), "reply", request.user)

    return render(
        request,
        "chiebukuro/post.html",
        {
            **board_context(request, "posts", current_region(request)),
            "post": post,
            "replies": replies,
            "login_url": login_url(request),
        },
    )


STAMP_LABELS = {key: (emoji, label) for key, emoji, label in STAMPS}


@board_open
@require_POST
@login_required
def stamp(request):
    """スタンプを押す・取り消す (つぶやき・返信・回答)。自分の書きこみには押せない"""

    target = request.POST.get("target", "")
    key = request.POST.get("stamp", "")
    target_id = request.POST.get("target_id", "")
    models_by_target = {"post": Post, "reply": PostReply, "answer": Answer}
    if target not in models_by_target or key not in STAMP_LABELS or not target_id.isdigit():
        raise Http404
    obj = get_object_or_404(models_by_target[target], pk=int(target_id), status=Status.PUBLISHED)
    author = obj.author
    fallback = {
        "post": lambda: reverse("chiebukuro:post", args=[obj.pk]),
        "reply": lambda: reverse("chiebukuro:post", args=[obj.post_id]) + f"#r{obj.pk}",
        "answer": lambda: reverse("chiebukuro:question", args=[obj.question_id]) + f"#a{obj.pk}",
    }[target]()

    if author is None or author.pk != request.user.pk:
        deleted, _ = Reaction.objects.filter(target=target, target_id=obj.pk, user=request.user, stamp=key).delete()
        if not deleted:
            try:
                Reaction.objects.create(target=target, target_id=obj.pk, user=request.user, stamp=key, target_author=author)
            except IntegrityError:
                pass
            else:
                emoji, label = STAMP_LABELS[key]
                what = {"post": "つぶやき", "reply": "返信", "answer": "回答"}[target]
                notify(author, Notification.Kind.STAMP, f"あなたの{what}「{short(obj.body, 20)}」に {emoji}{label}", fallback, actor=request.user)
    return redirect(safe_next(request, fallback))


@board_open
@require_POST
@login_required
def delete_post(request, pk):

    post = get_object_or_404(Post, pk=pk, author=request.user)
    post.status = Status.HIDDEN
    post.save(update_fields=["status"])
    messages.success(request, "つぶやきを消しました。")
    return redirect("chiebukuro:posts")


@board_open
def new_choice(request):
    """HOME の「＋」: 何を書くか選ぶ"""

    return render(request, "chiebukuro/new.html", board_context(request, "new", current_region(request)))


# =========================================================
# 質問と答え
# =========================================================

QUESTION_SORTS = {
    "new": "新着",
    "open": "答え募集中",
    "popular": "人気",
}


@board_open
def question_index(request):

    region = current_region(request)
    sort = request.GET.get("sort", "new")
    if sort not in QUESTION_SORTS:
        sort = "new"
    theme = clean_choice(request.GET.get("theme", ""), THEME_CHOICES)
    query = (request.GET.get("q") or "").strip()[:60]

    if sort == "popular":
        questions = question_list(theme, region, "wanted", query).filter(answer_total__gt=0)
    else:
        questions = question_list(theme, region, sort, query)

    page = Paginator(questions, PER_PAGE).get_page(request.GET.get("page"))
    best_answers(page.object_list)

    return render(
        request,
        "chiebukuro/questions.html",
        {
            **board_context(request, "questions", region),
            "page": page,
            "sort": sort,
            "sorts": QUESTION_SORTS,
            "theme": theme,
            "themes": THEMES,
            "query": query,
            "open_total": question_list(theme, region, "open").count(),
        },
    )


@board_open
def question_detail(request, pk):

    question = get_object_or_404(Question, pk=pk)
    if question.status != Status.PUBLISHED and not request.user.is_staff:
        raise Http404

    error = ""
    draft = ""

    if request.method == "POST":
        draft = (request.POST.get("body") or "").strip()
        guest_name, guest_email, error = guest_fields(request)
        if error:
            pass
        elif not draft:
            error = "答えを入力してください。"
        elif len(draft) > ANSWER_MAX_LENGTH:
            error = f"答えは{ANSWER_MAX_LENGTH}文字までです。"
        elif not request.user.is_authenticated and sign_in_guest(request, guest_name, guest_email) is None:
            error = GUEST_LIMIT_ERROR
        else:
            # 二度押し: 同じ人の同じ答えがもうあれば追加しない
            exists = question.answers.filter(author=request.user, body=draft).exists()
            photo_url, error = ("", "") if exists else take_photo(request, "answers")
        if not error:
            if not exists:
                answer = Answer.objects.create(
                    question=question,
                    photo_url=photo_url,
                    body=draft,
                    author=request.user,
                    nickname=user_nickname(request.user),
                    is_staff=request.user.is_staff,
                    unsure=request.POST.get("unsure") == "yes",
                )
                Question.objects.filter(pk=question.pk).update(last_answered_at=answer.created_at)
                notify_answer(request, question, answer)
            messages.success(request, "答えを書き込みました。ありがとうございます！")
            return redirect(reverse("chiebukuro:question", args=[question.pk]) + "#answers")

    # 参考になった数の多い順 (同じなら古い順)。いちばん上を「いちばん参考になった」として目立たせる
    answers = list(
        question.answers.filter(status=Status.PUBLISHED)
        .annotate(thanks_total=Count("thanks"))
        .order_by("-thanks_total", "created_at")
    )
    attach_stamps(answers, "answer", request.user)
    # ベストアンサー: 質問した人 (か運営) が選んだものを一番上に。選ばれていなければ「参考になった」がいちばん多い回答
    chosen = next((answer for answer in answers if answer.pk == question.best_answer_id), None)
    if chosen:
        answers.remove(chosen)
        answers.insert(0, chosen)
    best_answer = chosen or (answers[0] if answers and answers[0].thanks_total > 0 else None)
    can_choose = request.user.is_authenticated and (request.user.pk == question.author_id or request.user.is_staff)
    thanked = set()
    interested = False
    if request.user.is_authenticated:
        thanked = set(Thanks.objects.filter(user=request.user, answer__question=question).values_list("answer_id", flat=True))
        interested = Interest.objects.filter(user=request.user, question=question).exists()

    related = list(
        Question.objects.filter(status=Status.PUBLISHED, theme=question.theme)
        .exclude(pk=question.pk)
        .annotate(answer_total=Count("answers", filter=Q(answers__status=Status.PUBLISHED)))
        .order_by("-last_answered_at", "-created_at")[:5]
    )

    return render(
        request,
        "chiebukuro/question.html",
        {
            **board_context(request, "questions", current_region(request)),
            "question": question,
            "theme_label": THEME_LABELS.get(question.theme, ""),
            "question_region": REGION_LABELS.get(question.region, ""),
            "answers": answers,
            "best_answer": best_answer,
            "thanked": thanked,
            "interested": interested,
            "interest_total": question.interests.count() + question.survey_interest_count,
            "error": error,
            "draft": draft,
            "unsure": request.method == "POST" and request.POST.get("unsure") == "yes",
            "max_length": ANSWER_MAX_LENGTH,
            "related": related,
            "login_url": login_url(request),
            "chosen": chosen,
            "can_choose": can_choose,
        },
    )


@board_open
@require_POST
@login_required
def choose_best(request, pk):
    """
    質問した人 (か運営) が、ベストアンサーを選ぶ・やめる。選ぶと「解決済み」になり、回答した人に知らせる。
    answer=0 なら、ベストアンサーなしで「解決しました」/「まだ解決していない」に切りかえる。
    """

    question = get_object_or_404(Question, pk=pk, status=Status.PUBLISHED)
    if request.user.pk != question.author_id and not request.user.is_staff:
        raise Http404
    answer_id = request.POST.get("answer", "")
    url = reverse("chiebukuro:question", args=[question.pk])
    if answer_id.isdigit() and int(answer_id):
        answer = get_object_or_404(Answer, pk=int(answer_id), question=question, status=Status.PUBLISHED)
        if question.best_answer_id == answer.pk:
            question.best_answer = None
            messages.success(request, "ベストアンサーをやめました。")
        else:
            question.best_answer = answer
            question.solved_at = question.solved_at or timezone.now()
            if answer.author_id:
                notify(answer.author, Notification.Kind.BEST, f"あなたの回答がベストアンサーに選ばれました「{short(question.body, 24)}」", url + f"#a{answer.pk}", actor=request.user)
            messages.success(request, "ベストアンサーに選びました。ありがとうございました！")
    else:
        question.solved_at = None if question.solved_at else timezone.now()
        if not question.solved_at:
            question.best_answer = None
        messages.success(request, "解決済みにしました。" if question.solved_at else "「回答募集中」にもどしました。")
    question.save(update_fields=["best_answer", "solved_at"])
    return redirect(url + "#answers")


def notify_answer(request, question, answer):
    """質問した人と「私も知りたい」を押した人に、答えがついたと知らせる"""

    url = reverse("chiebukuro:question", args=[question.pk]) + f"#a{answer.pk}"
    if question.author_id:
        notify(question.author, Notification.Kind.ANSWER, f"あなたの質問「{short(question.body, 24)}」に答えがつきました", url, actor=request.user)
        email_answer(request, question, url)
    interests = question.interests.select_related("user")
    if question.author_id:
        interests = interests.exclude(user_id=question.author_id)
    for interest in interests:
        notify(interest.user, Notification.Kind.ANSWER, f"知りたい質問「{short(question.body, 24)}」に答えがつきました", url, actor=request.user)


# 質問の例: 具体的な名前 (お店・手続き・地域) が入った質問ほど、役に立つ答えが集まる
ASK_EXAMPLES = [
    "Migros と Coop、お米がいちばん安いのはどこ？",
    "チューリッヒで日本語の通じる歯医者さんは？",
    "滞在許可（B許可）の更新、何週間前に申しこんだ？",
    "Winterthur で、夜に通えるドイツ語学校のおすすめは？",
    "SBB の Halbtax、元を取れるのは月に何回乗る人？",
]

GUEST_LIMIT_ERROR = "いまは送れませんでした。少し時間をおくか、ログインしてから書きこんでください。"


def email_answer(request, question, url):
    """メールで知らせてほしいと書いた人 (登録なしで質問した人など) に、回答がついたことをメールで"""

    import threading

    from pre_survey.alerts import _send

    author = question.author
    if not author.email or author.pk == request.user.pk:
        return
    if not BoardProfile.objects.filter(user=author, email_answer=True).exists():
        return
    body = (
        f"スイス掲示板で、あなたの質問に回答がつきました。\n\n「{short(question.body, 60)}」\n\n"
        f"{request.build_absolute_uri(url)}\n\n"
        "このメールが不要になったら、掲示板の「マイページ ＞ 設定」で止められます。\n"
    )
    threading.Thread(target=_send, args=("[スイス掲示板] 質問に回答がつきました", body, author.email), daemon=True).start()


@board_open
def ask(request):

    error = ""
    body = ""
    theme = clean_choice(request.GET.get("theme", ""), THEME_CHOICES)
    region = ""
    anonymous = False

    if request.method == "GET" and request.GET.get("body"):
        body = request.GET["body"].strip()[:QUESTION_MAX_LENGTH]

    if request.method == "POST":
        body = (request.POST.get("body") or "").strip()
        # テーマは選ばなくてもよい (あとで運営が分けられる)
        theme = clean_choice(request.POST.get("theme", ""), THEME_CHOICES) or "other"
        region = clean_choice(request.POST.get("question_region", ""), BOARD_REGION_CHOICES)
        anonymous = request.POST.get("anonymous") == "1"
        guest_name, guest_email, error = guest_fields(request)

        if error:
            pass
        elif not body:
            error = "質問を入力してください。"
        elif len(body) > QUESTION_MAX_LENGTH:
            error = f"質問は{QUESTION_MAX_LENGTH}文字までです。"
        elif not request.user.is_authenticated and sign_in_guest(request, guest_name, guest_email) is None:
            error = GUEST_LIMIT_ERROR
        else:
            question = Question.objects.filter(author=request.user, body=body).first()
            photo_url = ""
            if question is None:
                photo_url, error = take_photo(request, "questions")
        if not error:
            if question is None:
                question = Question.objects.create(
                    photo_url=photo_url,
                    body=body,
                    theme=theme,
                    region=region,
                    source=Question.Source.MEMBER,
                    author=request.user,
                    nickname=user_nickname(request.user),
                    is_anonymous=anonymous,
                )
                notify_staff(request, "新しい質問", question.body, reverse("admin:chiebukuro_question_change", args=[question.pk]))
            messages.success(request, "質問を書き込みました。答えがついたら🔔でお知らせします。" + (" メールでもお知らせします。" if request.user.email and is_guest(request.user) else ""))
            return redirect("chiebukuro:question", pk=question.pk)

    return render(
        request,
        "chiebukuro/ask.html",
        {
            **board_context(request, "questions", current_region(request)),
            "body": body,
            "theme": theme,
            "question_region": region,
            "anonymous": anonymous,
            "themes": THEMES,
            "error": error,
            "max_length": QUESTION_MAX_LENGTH,
            "nickname": user_nickname(request.user),
            "examples": question_examples() or ASK_EXAMPLES,
        },
    )


@board_open
@require_POST
@login_required
def toggle_interest(request, pk):

    question = get_object_or_404(Question, pk=pk, status=Status.PUBLISHED)
    deleted, _ = Interest.objects.filter(question=question, user=request.user).delete()
    if not deleted:
        try:
            Interest.objects.create(question=question, user=request.user)
        except IntegrityError:
            pass
    return redirect(safe_next(request, reverse("chiebukuro:question", args=[pk])))


@board_open
@require_POST
@login_required
def toggle_thanks(request, pk):

    answer = get_object_or_404(Answer, pk=pk, status=Status.PUBLISHED)
    if answer.author_id != request.user.pk:
        deleted, _ = Thanks.objects.filter(answer=answer, user=request.user).delete()
        if not deleted:
            try:
                Thanks.objects.create(answer=answer, user=request.user)
            except IntegrityError:
                pass
    return redirect(reverse("chiebukuro:question", args=[answer.question_id]) + f"#a{answer.pk}")


@board_open
@require_POST
@login_required
def delete_answer(request, pk):

    answer = get_object_or_404(Answer, pk=pk, author=request.user)
    question_id = answer.question_id
    answer.delete()
    messages.success(request, "答えを消しました。")
    return redirect("chiebukuro:question", pk=question_id)


# =========================================================
# ゆずりあい
# =========================================================

# 2026-11-24 Taro: 貸します・借りたいは「貸し借り」の別のページに (ゆずりあいは、ゆずります・ください)
LEND_KINDS = ("lend", "borrow")


def item_tab(kind):
    return "lending" if kind in LEND_KINDS else "items"


def item_kinds(area):
    return [(value, label) for value, label in Item.Kind.choices if (value in LEND_KINDS) == (area == "lending")]


@board_open
def lending_list(request):
    return item_list(request, area="lending")


@board_open
def item_list(request, area="items"):

    region = current_region(request)
    kind = clean_choice(request.GET.get("kind", ""), Item.Kind.choices)
    if kind and item_tab(kind) != area:
        # 古いリンク (ゆずりあい?kind=lend など) は、正しいページへ
        return redirect(reverse(f"chiebukuro:{item_tab(kind)}") + "?" + request.GET.urlencode())
    kinds = item_kinds(area)
    genre = clean_choice(request.GET.get("genre", ""), Genre.choices)
    show_done = request.GET.get("all") == "1"

    items = by_region(Item.objects.filter(status=Status.PUBLISHED, kind__in=[value for value, _ in kinds]), region)
    if kind:
        items = items.filter(kind=kind)
    if genre:
        items = items.filter(genre=genre)
    if not show_done:
        items = items.exclude(state=Item.State.DONE)
    items = items.annotate(request_total=Count("requests")).order_by("-created_at")

    page = Paginator(items, PER_PAGE).get_page(request.GET.get("page"))

    return render(
        request,
        "chiebukuro/items.html",
        {
            **board_context(request, area, region),
            "area": area,
            "page_title": "貸し借り" if area == "lending" else "ゆずりあい",
            "voices": survey_share_voices() if area == "items" else None,
            "page": page,
            "kind": kind,
            "kinds": kinds,
            "genre": genre,
            "genres": Genre.choices,
            "show_done": show_done,
            "new_label": ITEM_NEW_LABELS.get(kind, "貸し借りに出す" if area == "lending" else "ゆずりあいに出す"),
        },
    )


# 2026-11-23 Taro: ゆずりあいは1人1日10件まで (スイス時間の0時で切りかわる)
ITEMS_PER_DAY = 10

# 種類ごとの「出す」ボタンの言葉 (すべて = ゆずりあいに出す)
ITEM_NEW_LABELS = {
    "give": "ゆずります",
    "want": "ゆずってほしい",
    "lend": "貸します",
    "borrow": "借りたい",
}


ITEM_HINTS = {
    "give": ("ゆずる物", "例: ベビーカー（2019年製）", "サイズ・状態・受け渡しできる日など"),
    "want": ("さがしている物", "例: 子ども用のスキーブーツ 20cm", "サイズ・いつまでにほしいかなど"),
    "lend": ("貸せる物", "例: 日本語の絵本 10冊", "貸せる期間・返し方など"),
    "borrow": ("借りたい物", "例: スーツケース（大）", "いつからいつまでか・使い道など"),
}


@board_open
@login_required
def item_new(request):

    error = ""
    kind = clean_choice(request.POST.get("kind", "") if request.method == "POST" else request.GET.get("kind", ""), Item.Kind.choices) or Item.Kind.GIVE
    values = {"title": "", "body": "", "genre": "", "item_region": current_region(request), "place": ""}

    if request.method == "POST":
        values = {
            "title": (request.POST.get("title") or "").strip(),
            "body": (request.POST.get("body") or "").strip(),
            "genre": clean_choice(request.POST.get("genre", ""), Genre.choices),
            "item_region": clean_choice(request.POST.get("item_region", ""), BOARD_REGION_CHOICES),
            "place": (request.POST.get("place") or "").strip()[:80],
        }
        if not values["title"]:
            error = "品物の名前を入力してください。"
        elif len(values["title"]) > ITEM_TITLE_MAX_LENGTH:
            error = f"名前は{ITEM_TITLE_MAX_LENGTH}文字までです。"
        elif len(values["body"]) > ITEM_BODY_MAX_LENGTH:
            error = f"説明は{ITEM_BODY_MAX_LENGTH}文字までです。"
        elif not values["genre"]:
            error = "ジャンルを選んでください。"
        elif request.POST.get("agree") != "yes":
            error = "ルールを確認して、チェックを入れてください。"
        elif (
            not request.user.is_staff
            and Item.objects.filter(owner=request.user, created_at__date=timezone.localdate()).count() >= ITEMS_PER_DAY
        ):
            error = f"ゆずりあいに出せるのは、1日{ITEMS_PER_DAY}件までです。また明日お願いします。"
        else:
            photo_url, error = take_photo(request, "items")
            if not error:
                item = Item.objects.create(
                    kind=kind,
                    genre=values["genre"],
                    title=values["title"],
                    body=values["body"],
                    region=values["item_region"],
                    place=values["place"],
                    owner=request.user,
                    nickname=user_nickname(request.user),
                    photo_url=photo_url,
                )
                notify_staff(request, f"新しい「{item.get_kind_display()}」", item.title, reverse("admin:chiebukuro_item_change", args=[item.pk]))
                messages.success(request, f"書き込みました。「{item.request_word}」が届いたら🔔でお知らせします。")
                return redirect("chiebukuro:item", pk=item.pk)

    hint = ITEM_HINTS[kind]
    return render(
        request,
        "chiebukuro/item_form.html",
        {
            **board_context(request, item_tab(kind), current_region(request)),
            "kind": kind,
            "kinds": item_kinds(item_tab(kind)),
            "genres": Genre.choices,
            "values": values,
            "error": error,
            "title_max": ITEM_TITLE_MAX_LENGTH,
            "body_max": ITEM_BODY_MAX_LENGTH,
            "title_label": hint[0],
            "title_placeholder": hint[1],
            "body_placeholder": hint[2],
        },
    )


@board_open
def item_detail(request, pk):

    item = get_object_or_404(Item.objects.select_related("owner"), pk=pk)
    if item.status != Status.PUBLISHED and not request.user.is_staff and request.user.pk != item.owner_id:
        raise Http404

    my_request = None
    requests_for_owner = []
    if request.user.is_authenticated:
        if request.user.pk == item.owner_id:
            requests_for_owner = list(item.requests.order_by("-is_chosen", "created_at"))
        else:
            my_request = item.requests.filter(requester=request.user).first()

    return render(
        request,
        "chiebukuro/item.html",
        {
            **board_context(request, item_tab(item.kind), current_region(request)),
            "item": item,
            "is_owner": request.user.is_authenticated and request.user.pk == item.owner_id,
            "my_request": my_request,
            "requests_for_owner": requests_for_owner,
            "item_region": REGION_LABELS.get(item.region, ""),
            "message_max": MESSAGE_MAX_LENGTH,
            "login_url": login_url(request),
        },
    )


def start_talk(request, *, item=None, notice=None):
    """2人だけのやりとりを始める (最初のメッセージつき)。すでにあればそれを返す。"""

    subject = item or notice
    body = (request.POST.get("body") or "").strip()[:MESSAGE_MAX_LENGTH]
    if not body:
        return None, "ひとことメッセージを書いてください。"

    with transaction.atomic():
        talk_request, created = ItemRequest.objects.get_or_create(
            item=item,
            notice=notice,
            requester=request.user,
            defaults={"nickname": user_nickname(request.user)},
        )
        if created:
            Message.objects.create(request=talk_request, sender=request.user, body=body)
            now = timezone.now()
            ItemRequest.objects.filter(pk=talk_request.pk).update(last_message_at=now, requester_read_at=now)
            word = item.request_word if item else "問い合わせ"
            notify(
                subject.owner,
                Notification.Kind.TALK,
                f"「{short(subject.title, 24)}」に「{word}」が届きました",
                reverse("chiebukuro:talk", args=[talk_request.pk]),
                actor=request.user,
            )
    return talk_request, ""


@board_open
@require_POST
@login_required
def item_request(request, pk):
    """「ほしい」「ゆずれます」「借りたい」「貸せます」+ ひとこと"""

    item = get_object_or_404(Item, pk=pk, status=Status.PUBLISHED)

    if item.owner_id == request.user.pk:
        return redirect("chiebukuro:item", pk=pk)

    existing = item.requests.filter(requester=request.user).first()
    if existing:
        return redirect("chiebukuro:talk", pk=existing.pk)

    if item.state != Item.State.OPEN:
        messages.error(request, "この書き込みは、もう相手が決まっています。")
        return redirect("chiebukuro:item", pk=pk)

    talk_request, error = start_talk(request, item=item)
    if error:
        messages.error(request, error)
        return redirect("chiebukuro:item", pk=pk)

    messages.success(request, f"「{item.request_word}」を送りました。返事が来たら🔔でお知らせします。")
    return redirect("chiebukuro:talk", pk=talk_request.pk)


@board_open
@require_POST
@login_required
def item_state(request, pk):
    """出した人が状態を変える (受付中に戻す・おわりにする)・取り下げる"""

    item = get_object_or_404(Item, pk=pk, owner=request.user)

    if request.POST.get("delete") == "yes":
        item.status = Status.HIDDEN
        item.save(update_fields=["status", "updated_at"])
        messages.success(request, "書き込みを取り下げました。")
        return redirect(f"chiebukuro:{item_tab(item.kind)}")

    state = request.POST.get("state", "")
    if state in Item.State.values:
        item.state = state
        item.save(update_fields=["state", "updated_at"])
        if state == Item.State.OPEN:
            item.requests.update(is_chosen=False)
        messages.success(request, f"「{item.state_label()}」にしました。")

    return redirect("chiebukuro:item", pk=pk)


# =========================================================
# 募集・告知
# =========================================================

NOTICE_FILTERS = {
    "": "すべて",
    "shop": "お店・サービス",
    "lesson": "教室",
    "event": "イベント",
    "friends": "仲間・その他",
    "sitter": "シッター",
}


@board_open
def notice_list(request):

    region = current_region(request)
    kind = request.GET.get("kind", "")
    if kind not in NOTICE_FILTERS:
        kind = ""

    notices = by_region(active_notices(), region)
    if kind == "sitter":
        notices = notices.filter(kind__in=Notice.SITTER_KINDS)
    elif kind == "friends":
        notices = notices.filter(kind__in=["friends", "other"])
    elif kind:
        notices = notices.filter(kind=kind)

    page = Paginator(notices.order_by("-is_pr", "-created_at"), PER_PAGE).get_page(request.GET.get("page"))

    return render(
        request,
        "chiebukuro/notices.html",
        {
            **board_context(request, "notices", region),
            "page": page,
            "kind": kind,
            "filters": NOTICE_FILTERS,
        },
    )


@board_open
@login_required
def notice_new(request):

    today_start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    if Notice.objects.filter(owner=request.user, is_sample=False, created_at__gte=today_start).count() >= NOTICES_PER_DAY:
        messages.info(request, f"募集・告知は1人1日{NOTICES_PER_DAY}件までです。また明日出してください。")
        return redirect("chiebukuro:notices")

    error = ""
    kind = clean_choice(request.GET.get("kind", ""), Notice.Kind.choices)
    values = {"kind": kind, "title": "", "body": "", "notice_region": current_region(request), "place": "", "event_date": "", "link": ""}

    if request.method == "POST":
        values = {
            "kind": clean_choice(request.POST.get("kind", ""), Notice.Kind.choices),
            "title": (request.POST.get("title") or "").strip(),
            "body": (request.POST.get("body") or "").strip(),
            "notice_region": clean_choice(request.POST.get("notice_region", ""), BOARD_REGION_CHOICES),
            "place": (request.POST.get("place") or "").strip()[:80],
            "event_date": (request.POST.get("event_date") or "").strip(),
            "link": (request.POST.get("link") or "").strip()[:500],
        }
        event_date = None
        if values["event_date"]:
            try:
                event_date = date.fromisoformat(values["event_date"])
            except ValueError:
                error = "日にちの形が正しくありません。"

        if error:
            pass
        elif not values["kind"]:
            error = "種類を選んでください。"
        elif not values["title"]:
            error = "タイトルを入力してください。"
        elif len(values["title"]) > ITEM_TITLE_MAX_LENGTH:
            error = f"タイトルは{ITEM_TITLE_MAX_LENGTH}文字までです。"
        elif not values["body"]:
            error = "内容を入力してください。"
        elif len(values["body"]) > NOTICE_BODY_MAX_LENGTH:
            error = f"内容は{NOTICE_BODY_MAX_LENGTH}文字までです。"
        elif values["link"] and not values["link"].startswith(("https://", "http://")):
            error = "リンクは https:// から始まるURLを入れてください。"
        elif request.POST.get("agree") != "yes":
            error = "ルールを確認して、チェックを入れてください。"
        else:
            photo_url, error = take_photo(request, "notices")
        if not error:
            notice = Notice.objects.create(
                photo_url=photo_url,
                kind=values["kind"],
                title=values["title"],
                body=values["body"],
                region=values["notice_region"],
                place=values["place"],
                event_date=event_date,
                link=values["link"],
                owner=request.user,
                nickname=user_nickname(request.user),
            )
            notify_staff(request, "新しい募集・告知", notice.title, reverse("admin:chiebukuro_notice_change", args=[notice.pk]))
            messages.success(request, f"告知を出しました。{Notice.DAYS}日間のせます。")
            return redirect("chiebukuro:notice", pk=notice.pk)

    return render(
        request,
        "chiebukuro/notice_form.html",
        {
            **board_context(request, "notices", current_region(request)),
            "values": values,
            "kinds": Notice.Kind.choices,
            "error": error,
            "title_max": ITEM_TITLE_MAX_LENGTH,
            "body_max": NOTICE_BODY_MAX_LENGTH,
            "days": Notice.DAYS,
            "per_day": NOTICES_PER_DAY,
        },
    )


@board_open
def notice_detail(request, pk):

    notice = get_object_or_404(Notice.objects.select_related("owner"), pk=pk)
    is_owner = request.user.is_authenticated and request.user.pk == notice.owner_id
    if notice.status != Status.PUBLISHED and not request.user.is_staff and not is_owner:
        raise Http404

    my_request = None
    inquiries = []
    if request.user.is_authenticated:
        if is_owner:
            inquiries = list(notice.requests.order_by("-last_message_at"))
        else:
            my_request = notice.requests.filter(requester=request.user).first()

    return render(
        request,
        "chiebukuro/notice.html",
        {
            **board_context(request, "notices", current_region(request)),
            "notice": notice,
            "is_owner": is_owner,
            "my_request": my_request,
            "inquiries": inquiries,
            "notice_region": REGION_LABELS.get(notice.region, ""),
            "message_max": MESSAGE_MAX_LENGTH,
            "login_url": login_url(request),
        },
    )


@board_open
@require_POST
@login_required
def notice_request(request, pk):
    """告知への問い合わせ (2人だけのやりとり)"""

    notice = get_object_or_404(Notice, pk=pk, status=Status.PUBLISHED)
    if notice.owner_id == request.user.pk:
        return redirect("chiebukuro:notice", pk=pk)
    existing = notice.requests.filter(requester=request.user).first()
    if existing:
        return redirect("chiebukuro:talk", pk=existing.pk)
    if not notice.is_active:
        messages.error(request, "この告知は、もう終わっています。")
        return redirect("chiebukuro:notice", pk=pk)

    talk_request, error = start_talk(request, notice=notice)
    if error:
        messages.error(request, error)
        return redirect("chiebukuro:notice", pk=pk)
    messages.success(request, "問い合わせを送りました。返事が来たら🔔でお知らせします。")
    return redirect("chiebukuro:talk", pk=talk_request.pk)


@board_open
@require_POST
@login_required
def notice_withdraw(request, pk):

    notice = get_object_or_404(Notice, pk=pk, owner=request.user)
    notice.status = Status.HIDDEN
    notice.save(update_fields=["status", "updated_at"])
    messages.success(request, "告知を取り下げました。")
    return redirect("chiebukuro:notices")


# =========================================================
# 2人だけのやりとり
# =========================================================

@board_open
@login_required
def talk(request, pk):

    talk_request = get_object_or_404(ItemRequest.objects.select_related("item", "notice", "requester"), pk=pk)
    if not talk_request.is_member(request.user):
        raise Http404

    is_owner = request.user.pk == talk_request.owner_id
    subject = talk_request.subject

    if request.method == "POST":
        body = (request.POST.get("body") or "").strip()[:MESSAGE_MAX_LENGTH]
        if body:
            last = talk_request.messages.order_by("-created_at").first()
            if not (last and last.sender_id == request.user.pk and last.body == body):
                Message.objects.create(request=talk_request, sender=request.user, body=body)
                talk_request.last_message_at = timezone.now()
                talk_request.save(update_fields=["last_message_at"])
                other = talk_request.requester if is_owner else subject.owner
                notify(
                    other,
                    Notification.Kind.TALK,
                    f"「{short(subject.title, 24)}」のやりとりに、新しいメッセージ",
                    reverse("chiebukuro:talk", args=[pk]) + "#bottom",
                    actor=request.user,
                )
        return redirect(reverse("chiebukuro:talk", args=[pk]) + "#bottom")

    # 読んだ印 (このやりとりのお知らせも既読に)
    field = "owner_read_at" if is_owner else "requester_read_at"
    setattr(talk_request, field, timezone.now())
    talk_request.save(update_fields=[field])
    Notification.objects.filter(
        user=request.user, read_at__isnull=True, url__startswith=reverse("chiebukuro:talk", args=[pk])
    ).update(read_at=timezone.now())

    return render(
        request,
        "chiebukuro/talk.html",
        {
            **board_context(request, "me"),
            "talk": talk_request,
            "subject": subject,
            "item": talk_request.item,
            "notice": talk_request.notice,
            "is_owner": is_owner,
            "other_name": talk_request.other_name(request.user),
            "talk_messages": talk_request.messages.all(),
            "message_max": MESSAGE_MAX_LENGTH,
        },
    )


@board_open
@require_POST
@login_required
def talk_choose(request, pk):
    """品物を出した人が「この人に決める」"""

    talk_request = get_object_or_404(ItemRequest.objects.select_related("item"), pk=pk, item__owner=request.user)
    item = talk_request.item

    with transaction.atomic():
        item.requests.update(is_chosen=False)
        item.state = Item.State.RESERVED
        item.save(update_fields=["state", "updated_at"])
        Message.objects.create(
            request=talk_request,
            sender=request.user,
            body=f"（{talk_request.display_name}さんに{item.deal_word}ことに決めました。受け渡しの日時と場所を決めましょう）",
        )
        talk_request.is_chosen = True
        talk_request.last_message_at = timezone.now()
        talk_request.save(update_fields=["is_chosen", "last_message_at"])
        notify(
            talk_request.requester,
            Notification.Kind.CHOSEN,
            f"「{short(item.title, 24)}」の相手に決まりました",
            reverse("chiebukuro:talk", args=[pk]) + "#bottom",
            actor=request.user,
        )

    messages.success(request, f"{talk_request.display_name}さんに決めました。")
    return redirect("chiebukuro:talk", pk=pk)


# =========================================================
# お知らせ・マイページ・プロフィール
# =========================================================

@board_open
@login_required
def notifications(request):

    rows = list(Notification.objects.filter(user=request.user)[:60])
    Notification.objects.filter(user=request.user, read_at__isnull=True).update(read_at=timezone.now())
    today = timezone.localdate()
    for row in rows:
        day = timezone.localdate(row.created_at)
        row.group = "今日" if day == today else ("昨日" if (today - day).days == 1 else ("この1週間" if (today - day).days < 7 else "それより前"))

    return render(
        request,
        "chiebukuro/notifications.html",
        {**board_context(request, "bell"), "rows": rows, "unread": 0},
    )


@board_open
@login_required
def my_thanks(request):
    """もらったありがとう: 自分の回答・つぶやきに押されたスタンプと「参考になった」(本人だけが見られる)"""

    rows = received_thanks(request.user)
    week = timezone.now() - timedelta(days=7)
    return render(
        request,
        "chiebukuro/thanks.html",
        {
            **board_context(request, "me"),
            "rows": rows,
            "week_people": len({row["actor"] for row in rows if row["created_at"] >= week}),
        },
    )


@board_open
@login_required
def my_page(request):
    """マイページ: 和食と同じ「メニューの一覧」の形。中身は各ページで"""

    user = request.user
    talks = list(my_talks(user))
    board_profile = BoardProfile.objects.filter(user=user).first()

    return render(
        request,
        "chiebukuro/me.html",
        {
            **board_context(request, "me"),
            "nickname": user_nickname(user),
            "home_region": REGION_LABELS.get(board_profile.region, "") if board_profile else "",
            "intro": board_profile.intro if board_profile else "",
            "counts": {
                "talks": len(talks),
                "unread_talks": sum(1 for talk_request in talks if talk_request.unread_for(user)),
                "posts": Post.objects.filter(author=user, status=Status.PUBLISHED).count(),
                "questions": Question.objects.filter(author=user, status=Status.PUBLISHED).count(),
                "answers": Answer.objects.filter(author=user, status=Status.PUBLISHED).count(),
                "wanted": Interest.objects.filter(user=user, question__status=Status.PUBLISHED).count(),
                "items": Item.objects.filter(owner=user).exclude(status=Status.HIDDEN).count()
                + Notice.objects.filter(owner=user, status=Status.PUBLISHED, is_sample=False).count(),
            },
        },
    )


MY_SECTIONS = {
    "talks": "2人だけのやりとり",
    "posts": "自分のつぶやき",
    "questions": "自分の質問",
    "answers": "自分の回答",
    "wanted": "私も知りたい質問",
    "items": "出しているもの",
}


@board_open
@login_required
def my_list(request, section):

    if section not in MY_SECTIONS:
        raise Http404
    user = request.user
    context = {**board_context(request, "me"), "section": section, "section_title": MY_SECTIONS[section]}

    if section == "talks":
        talks = list(my_talks(user))
        for talk_request in talks:
            talk_request.unread = talk_request.unread_for(user)
            talk_request.other = talk_request.other_name(user)
            talk_request.mine = talk_request.owner_id == user.pk
        context["talks"] = talks
    elif section == "posts":
        context["posts"] = mark_liked(list(
            annotate_posts(Post.objects.filter(author=user, status=Status.PUBLISHED)).select_related("author").order_by("-created_at")[:50]
        ), user)
    elif section in ("questions", "wanted"):
        questions = Question.objects.filter(status=Status.PUBLISHED)
        questions = questions.filter(author=user) if section == "questions" else questions.filter(interests__user=user)
        context["questions"] = list(
            questions.annotate(
                answer_total=Count("answers", filter=Q(answers__status=Status.PUBLISHED), distinct=True),
                interest_total=Count("interests", distinct=True) + F("survey_interest_count"),
            ).order_by("-created_at")[:50]
        )
    elif section == "answers":
        context["answers"] = list(
            Answer.objects.filter(author=user, status=Status.PUBLISHED, question__status=Status.PUBLISHED)
            .select_related("question").order_by("-created_at")[:50]
        )
    else:
        context["items"] = list(Item.objects.filter(owner=user).exclude(status=Status.HIDDEN).order_by("-created_at")[:50])
        context["notices"] = list(Notice.objects.filter(owner=user, status=Status.PUBLISHED, is_sample=False).order_by("-created_at")[:10])

    return render(request, "chiebukuro/my_list.html", context)


@board_open
@login_required
def settings_view(request):
    """設定: 表示 (ダークモード) と、プッシュ通知の頻度・種類"""

    from travel.models import UserProfile

    board_profile, _ = BoardProfile.objects.get_or_create(user=request.user)
    yapp_profile, _ = UserProfile.objects.get_or_create(user=request.user)
    toggles = ["push_answer", "push_reply", "push_stamp", "push_talk"]

    if request.method == "POST":
        theme = request.POST.get("theme", "")
        if theme in dict(UserProfile.THEME_CHOICES):
            yapp_profile.theme_preference = theme
            yapp_profile.save(update_fields=["theme_preference"])
        frequency = request.POST.get("push_frequency", "")
        if frequency in BoardProfile.PushFrequency.values:
            board_profile.push_frequency = frequency
        for field in toggles + DAILY_CARDS:
            setattr(board_profile, field, request.POST.get(field) == "1")
        # 「ずっと表示しない」か、1つもえらばなければ、自動では出さない
        board_profile.daily_popup = request.POST.get("daily_popup", "1") != "0" and any(
            getattr(board_profile, field) for field in DAILY_CARDS
        )
        board_profile.save()
        messages.success(request, "設定を保存しました。")
        return redirect("chiebukuro:settings")

    return render(
        request,
        "chiebukuro/settings.html",
        {
            **board_context(request, "me"),
            "board_profile": board_profile,
            "theme": yapp_profile.theme_preference,
            "themes": UserProfile.THEME_CHOICES,
            "frequencies": BoardProfile.PushFrequency.choices,
            "toggles": [(field, BoardProfile._meta.get_field(field).verbose_name, getattr(board_profile, field)) for field in toggles],
            "daily_cards": [
                (field, label, getattr(board_profile, field))
                for field, label in zip(DAILY_CARDS, ["お守り占い", "スイスドイツ語", "豆知識"])
            ],
            "vapid_public_key": getattr(django_settings, "VAPID_PUBLIC_KEY", "") or "",
        },
    )


@board_open
def tab_menu(request):
    """スマホ下のメニューを選ぶ (2026-12-13 Taro)。ログインしていなくても使える (この端末だけ)"""

    picked = tab_keys(request)
    error = ""
    if request.method == "POST":
        if request.POST.get("reset"):
            picked = list(TAB_DEFAULT)
        else:
            picked = [request.POST.get(f"tab{number}", "") for number in (1, 2, 3)]
        if len(set(picked)) != 3 or not all(key in TAB_KEYS for key in picked):
            error = "3つとも、ちがうものを選んでください。"
        else:
            value = ",".join(picked)
            if request.user.is_authenticated:
                board_profile, _ = BoardProfile.objects.get_or_create(user=request.user)
                board_profile.tab_menu = value
                board_profile.save(update_fields=["tab_menu", "updated_at"])
            messages.success(request, "下のメニューを変更しました。")
            response = redirect("chiebukuro:tab_menu")
            response.set_cookie(TAB_COOKIE, value, max_age=400 * 86400, samesite="Lax")
            return response

    return render(
        request,
        "chiebukuro/tab_menu.html",
        {
            **board_context(request, "tabmenu"),
            "choices": [(key, label) for key, label, _, _ in TAB_CHOICES],
            "picked": picked,
            "slots": [(number, picked[number - 1] if len(picked) >= number else "") for number in (1, 2, 3)],
            "error": error,
        },
    )


@board_open
@login_required
def kisekae(request):
    """着せかえ: 色 (6色) と日本の模様 (2026-11-18 Taro: 読むのに邪魔にならない、うすい和柄の背景)"""

    board_profile, _ = BoardProfile.objects.get_or_create(user=request.user)
    if request.method == "POST":
        if request.POST.get("color") in BoardProfile.Color.values:
            board_profile.color = request.POST["color"]
        if request.POST.get("pattern", "") in BoardProfile.Pattern.values:
            board_profile.pattern = request.POST.get("pattern", "")
        board_profile.color_auto = request.POST.get("color_auto") == "1"
        board_profile.pattern_auto = request.POST.get("pattern_auto") == "1"
        board_profile.save(update_fields=["color", "pattern", "color_auto", "pattern_auto", "updated_at"])
        messages.success(request, "着せかえを保存しました。")
        return redirect("chiebukuro:kisekae")

    return render(
        request,
        "chiebukuro/kisekae.html",
        {
            **board_context(request, "me"),
            "board_profile": board_profile,
            "colors": BoardProfile.Color.choices,
            "patterns": BoardProfile.Pattern.choices,
        },
    )


@login_required
@require_POST
def push_subscribe(request):

    from django.http import JsonResponse

    from news.push_views import parse_subscription

    data = parse_subscription(request)
    if data is None:
        return JsonResponse({"error": "Invalid subscription."}, status=400)
    PushDevice.objects.update_or_create(
        endpoint=data["endpoint"],
        defaults={"user": request.user, "p256dh": data["p256dh"], "auth": data["auth"]},
    )
    return JsonResponse({"success": True})


@login_required
@require_POST
def push_unsubscribe(request):

    import json

    from django.http import JsonResponse

    try:
        endpoint = json.loads(request.body).get("endpoint")
    except (ValueError, UnicodeDecodeError, AttributeError):
        endpoint = None
    if not isinstance(endpoint, str) or not endpoint:
        return JsonResponse({"error": "Invalid endpoint."}, status=400)
    PushDevice.objects.filter(endpoint=endpoint, user=request.user).delete()
    return JsonResponse({"success": True})


@login_required
@require_POST
def push_test(request):

    import json

    from django.http import JsonResponse

    from .push import send

    try:
        endpoint = json.loads(request.body).get("endpoint")
    except (ValueError, UnicodeDecodeError, AttributeError):
        endpoint = None
    devices = list(PushDevice.objects.filter(user=request.user, endpoint=endpoint or ""))
    if not devices:
        return JsonResponse({"error": "Not subscribed."}, status=404)
    if not send(devices, "テスト通知です", "この通知が見えていれば、スイス掲示板の通知は届きます。", reverse("chiebukuro:settings"), "chiebukuro-test"):
        return JsonResponse({"error": "Send failed."}, status=502)
    return JsonResponse({"success": True})


@board_open
@login_required
def profile_edit(request):

    from travel.models import UserProfile

    board_profile, _ = BoardProfile.objects.get_or_create(user=request.user)
    yapp_profile, _ = UserProfile.objects.get_or_create(user=request.user)
    error = ""
    nickname = user_nickname(request.user)

    if request.method == "POST":
        nickname = (request.POST.get("nickname") or "").strip()
        intro = (request.POST.get("intro") or "").strip()
        board_profile.region = clean_choice(request.POST.get("home_region", ""), BOARD_REGION_CHOICES)
        board_profile.intro = intro
        kind = request.POST.get("avatar_kind", board_profile.avatar_kind)
        if kind in BoardProfile.AvatarKind.values:
            board_profile.avatar_kind = kind
        board_profile.avatar_parts = avatar_art.from_post(request.POST)
        photo_url, photo_error = take_photo(request, "profiles")
        if photo_url:
            board_profile.photo_url = photo_url
        if board_profile.avatar_kind == BoardProfile.AvatarKind.PHOTO and not board_profile.photo_url and not photo_error:
            photo_error = "写真を選んでください。"
        if photo_error:
            error = photo_error
        elif not nickname:
            error = "ニックネームを入力してください。"
        elif len(nickname) > 30:
            error = "ニックネームは30文字までです。"
        elif len(intro) > 160:
            error = "ひとことは160文字までです。"
        elif nickname != user_nickname(request.user) and board_profile.next_nickname_change():
            when = timezone.localtime(board_profile.next_nickname_change())
            error = f"ニックネームは、続けて変えられません。次に変えられるのは {when.month}月{when.day}日 {when:%H:%M} からです。"
        else:
            renamed = nickname != user_nickname(request.user)
            if renamed:
                # はじめて名前をつけるとき (ユーザーIDのまま) は回数に入れない
                if yapp_profile.nickname:
                    board_profile.nickname_changes += 1
                    board_profile.nickname_changed_at = timezone.now()
                rename_member_content(request.user, nickname)
            yapp_profile.nickname = nickname
            yapp_profile.save(update_fields=["nickname"])
            board_profile.save()
            messages.success(request, "プロフィールを保存しました。")
            return redirect("chiebukuro:profile", username=request.user.username)

    return render(
        request,
        "chiebukuro/profile_edit.html",
        {
            **board_context(request, "me"),
            "nickname": nickname,
            "board_profile": board_profile,
            "avatar_groups": avatar_art.choices_for_editor(board_profile.avatar_parts),
            "avatar_kinds": BoardProfile.AvatarKind.choices,
            "next_nickname_change": board_profile.next_nickname_change(),
            "error": error,
        },
    )


@login_required
@require_POST
def rules_agree(request):
    profile, _ = BoardProfile.objects.get_or_create(user=request.user)
    profile.rules_agreed_at = timezone.now()
    profile.save(update_fields=["rules_agreed_at"])
    from django.http import JsonResponse

    return JsonResponse({"ok": True})


@board_open
def rules(request):
    return render(request, "chiebukuro/rules.html", board_context(request, "me"))


def avatar_preview(request):
    """編集画面の見本 (選んだ組み合わせのイラスト)"""

    from django.http import HttpResponse

    response = HttpResponse(avatar_art.svg(avatar_art.from_post(request.GET)), content_type="image/svg+xml")
    response["Cache-Control"] = "public, max-age=86400"
    return response


@board_open
def profile(request, username):

    person = get_object_or_404(get_user_model(), username=username, is_active=True)
    show = request.GET.get("show", "posts")
    if show not in ("posts", "answers", "questions", "items"):
        show = "posts"

    posts = mark_liked(list(
        annotate_posts(Post.objects.filter(author=person, status=Status.PUBLISHED)).order_by("-created_at")[:30]
    ), request.user)
    answers = list(
        Answer.objects.filter(author=person, status=Status.PUBLISHED, question__status=Status.PUBLISHED)
        .select_related("question").order_by("-created_at")[:30]
    )
    # 匿名の質問は、本人が見るときだけ
    person_questions = Question.objects.filter(author=person, status=Status.PUBLISHED)
    if request.user != person:
        person_questions = person_questions.exclude(is_anonymous=True)
    questions = list(
        person_questions
        .annotate(answer_total=Count("answers", filter=Q(answers__status=Status.PUBLISHED)))
        .order_by("-created_at")[:30]
    )
    items = list(Item.objects.filter(owner=person, status=Status.PUBLISHED).exclude(state=Item.State.DONE)[:30])
    helpful = (
        Thanks.objects.filter(answer__author=person).count()
        + Reaction.objects.filter(target_author=person).count()
    )
    board_profile = BoardProfile.objects.filter(user=person).first()

    return render(
        request,
        "chiebukuro/profile.html",
        {
            **board_context(request, "me" if person == request.user else "profile"),
            "person": person,
            "nickname": user_nickname(person),
            "home_region": REGION_LABELS.get(board_profile.region, "") if board_profile else "",
            "intro": board_profile.intro if board_profile else "",
            "posts": posts,
            "answers": answers,
            "questions": questions,
            "items": items,
            "helpful": helpful,
            "show": show,
            "is_me": person == request.user,
        },
    )


# =========================================================
# 検索 (掲示板ぜんぶ)
# =========================================================

@board_open
def search(request):

    query = (request.GET.get("q") or "").strip()[:60]
    results = {}
    if query:
        results["questions"] = best_answers(list(question_list(query=query)[:10]))
        results["posts"] = mark_liked(list(
            annotate_posts(Post.objects.filter(status=Status.PUBLISHED, body__icontains=query)).order_by("-created_at")[:10]
        ), request.user)
        results["items"] = list(
            open_items().filter(Q(title__icontains=query) | Q(body__icontains=query)).order_by("-created_at")[:10]
        )
        results["notices"] = list(
            active_notices().filter(Q(title__icontains=query) | Q(body__icontains=query)).order_by("-created_at")[:10]
        )

    return render(
        request,
        "chiebukuro/search.html",
        {
            **board_context(request, "search"),
            "query": query,
            "results": results,
            "found": any(results.values()) if results else False,
        },
    )


@require_POST
@login_required
def staff_hide(request, kind, pk):
    """運営だけ: 役に立たない書きこみを非表示にする (アーカイブ。管理画面で「公開」に戻せる)"""

    if not request.user.is_staff:
        raise Http404
    models_by_kind = {"question": Question, "answer": Answer, "post": Post, "reply": PostReply}
    model = models_by_kind.get(kind)
    if model is None:
        raise Http404
    row = get_object_or_404(model, pk=pk)
    row.status = Status.HIDDEN
    row.save(update_fields=["status"])
    messages.success(request, "非表示にしました（管理画面で「公開」に戻せます）。")
    if kind == "question":
        return redirect("chiebukuro:questions")
    if kind == "post":
        return redirect("chiebukuro:posts")
    return redirect(safe_next(request, reverse("chiebukuro:home")))


@require_POST
@login_required
def staff_notice_pr(request, pk):
    """運営だけ: 宣伝に PR を付ける・はずす"""

    if not request.user.is_staff:
        raise Http404
    notice = get_object_or_404(Notice, pk=pk)
    notice.is_pr = not notice.is_pr
    notice.save(update_fields=["is_pr", "updated_at"])
    messages.success(request, "PR を付けました。" if notice.is_pr else "PR をはずしました。")
    return redirect("chiebukuro:notice", pk=pk)


@board_open
@login_required
def claim(request):
    """登録なしで書いた人 (ゲスト) が、ID とパスワードを決めて、ふつうのアカウントにする"""

    from django.contrib.auth import get_user_model, update_session_auth_hash
    from django.contrib.auth.password_validation import validate_password

    profile = BoardProfile.objects.filter(user=request.user, is_guest=True).first()
    if profile is None:
        return redirect("chiebukuro:me")
    error = ""
    username = ""
    email = request.user.email
    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        email = (request.POST.get("email") or "").strip()[:200]
        User = get_user_model()
        if not username or not all(ch.isascii() and (ch.isalnum() or ch in "_.-@+") for ch in username) or len(username) > 150:
            error = "ユーザーIDは半角の英数字で決めてください。"
        elif username.lower().startswith("guest_") or User.objects.filter(username__iexact=username).exclude(pk=request.user.pk).exists():
            error = "このユーザーIDは使えません。別のIDにしてください。"
        else:
            try:
                validate_password(password, request.user)
            except ValidationError as problem:
                error = " ".join(problem.messages)
        if not error:
            user = request.user
            user.username = username
            user.email = email
            user.set_password(password)
            user.save()
            update_session_auth_hash(request, user)
            profile.is_guest = False
            profile.save(update_fields=["is_guest"])
            messages.success(request, "アカウントにしました。ほかのスマホやパソコンからも、このIDとパスワードでログインできます。")
            return redirect("chiebukuro:me")
    return render(
        request,
        "chiebukuro/claim.html",
        {**board_context(request, "me"), "error": error, "username": username, "email": email, "nickname": user_nickname(request.user)},
    )


@require_POST
@login_required
def staff_post_photo(request, pk):
    """運営だけ: つぶやき (おもにBot) の写真を差し替える・消す。おでかけBotなら、おでかけアプリの写真も同じにする"""

    from .bots import change_photo

    if not request.user.is_staff:
        raise Http404
    post = get_object_or_404(Post, pk=pk)
    also = "おでかけアプリの写真も同じにしました。"
    credit = request.POST.get("credit", "").strip()[:200]
    link = request.POST.get("url", "").strip()[:1000]
    if request.POST.get("action") == "remove":
        synced = change_photo(post, "")
        messages.success(request, "写真を消しました。" + ("おでかけアプリの写真も消しました。" if synced else ""))
    elif request.FILES.get("photo"):
        url, error = take_photo(request, "posts")
        if error or not url:
            messages.error(request, error or PHOTO_ERROR)
        else:
            synced = change_photo(post, url, credit, "upload")
            messages.success(request, "写真を差し替えました。" + (also if synced else ""))
    elif link.startswith("https://"):
        from outings.photo_admin import commons_file, commons_photo

        name = commons_file(link)
        if name:
            # Wikimedia のページのURL: 写真そのもののURLとクレジットを調べる
            photo = commons_photo(name)
            synced = change_photo(post, photo["url"], credit or photo["credit"], "wikimedia", photo["source_url"], photo["license_url"])
        else:
            synced = change_photo(post, link, credit, "link")
        messages.success(request, "写真を差し替えました。" + (also if synced else ""))
    else:
        messages.error(request, "写真のファイルを選ぶか、https で始まる写真のURLを入れてください。")
    return redirect("chiebukuro:post", pk=post.pk)


@board_open
@require_POST
@login_required
def report(request):

    target = request.POST.get("target", "")
    target_id = request.POST.get("target_id", "")
    if target in ("question", "answer", "item", "post", "reply", "notice") and target_id.isdigit():
        Report.objects.create(
            target=target,
            target_id=int(target_id),
            reason=(request.POST.get("reason") or "").strip()[:500],
            reporter=request.user,
        )
        notify_staff(request, "通報", f"{target} #{target_id}", reverse("admin:chiebukuro_report_changelist"))
        messages.success(request, "運営に知らせました。確認します。ありがとうございます。")
    return redirect(safe_next(request, reverse("chiebukuro:home")))


def notify_staff(request, subject, text, admin_path):
    """運営にメールで知らせる (事前アンケートと同じ仕組み・送り先)"""

    import threading

    from django.conf import settings

    from pre_survey.alerts import _send

    recipient = getattr(settings, "ADMIN_NOTIFICATION_EMAIL", "")
    if not recipient:
        return
    body = f"{text}\n\n{request.build_absolute_uri(admin_path)}\n"
    threading.Thread(target=_send, args=(f"[スイス掲示板] {subject}", body, recipient), daemon=True).start()


@board_open
def contact(request):
    """運営へのお問い合わせ (広告・掲示板について・そのほか)"""

    kind = request.POST.get("kind") or request.GET.get("about") or Contact.Kind.BOARD
    if kind not in Contact.Kind.values:
        kind = Contact.Kind.BOARD
    message = (request.POST.get("message") or "").strip()
    email = (request.POST.get("email") or "").strip() or (request.user.email if request.user.is_authenticated else "")
    error = ""
    if request.method == "POST":
        if request.POST.get("website"):  # ロボットよけ
            return redirect("chiebukuro:home")
        if not message:
            error = "内容を書いてください。"
        else:
            Contact.objects.create(
                kind=kind, message=message[:3000], email=email[:254],
                user=request.user if request.user.is_authenticated else None,
            )
            notify_staff(request, "お問い合わせ", f"{Contact.Kind(kind).label}\n{email or '返信先なし'}\n\n{message[:3000]}", reverse("admin:chiebukuro_contact_changelist"))
            messages.success(request, "お問い合わせを送りました。ありがとうございます。")
            return redirect("chiebukuro:home")
    return render(request, "chiebukuro/contact.html", {
        **board_context(request, "contact"),
        "kinds": Contact.Kind.choices, "kind": kind, "message": message, "email": email, "error": error,
    })


@board_open
def install_guide(request):
    """ホーム画面に追加する方法 (SwissNews・和食と同じ案内)"""

    from config.pwa import install_guide_context

    return render(
        request,
        "chiebukuro/install.html",
        {**board_context(request, "install", current_region(request)), **install_guide_context(request, reverse("chiebukuro:home"))},
    )


# =========================================================
# 自分の書きこみの編集・削除
# =========================================================

def _edit_spec(kind):
    """編集できる書きこみと、その欄 (名前, 表示, 種類, 最大文字数, 必須, 選択肢)"""

    body = lambda limit, label="内容": ("body", label, "textarea", limit, True, None)
    region = (lambda name: ("region", "地域", "select", None, False, [("", "指定しない")] + list(BOARD_REGION_CHOICES)))
    specs = {
        "post": {
            "model": Post, "owner": "author", "label": "つぶやき", "photo": "posts", "edited": True,
            "fields": [body(POST_MAX_LENGTH), ("theme", "テーマ", "select", None, False, [("", "なし")] + list(THEMES)), region("region")],
            "back": lambda obj: reverse("chiebukuro:post", args=[obj.pk]),
        },
        "reply": {
            "model": PostReply, "owner": "author", "label": "返信", "photo": "replies", "edited": True,
            "fields": [body(ANSWER_MAX_LENGTH)],
            "back": lambda obj: reverse("chiebukuro:post", args=[obj.post_id]) + f"#r{obj.pk}",
        },
        "question": {
            "model": Question, "owner": "author", "label": "質問", "photo": "questions", "edited": True,
            "fields": [body(QUESTION_MAX_LENGTH, "質問"), ("theme", "テーマ", "select", None, True, list(THEMES)), region("region")],
            "back": lambda obj: reverse("chiebukuro:question", args=[obj.pk]),
        },
        "answer": {
            "model": Answer, "owner": "author", "label": "回答", "photo": "answers", "edited": True,
            "fields": [body(ANSWER_MAX_LENGTH, "回答"), ("unsure", "知らんけど", "checkbox", None, False, None)],
            "back": lambda obj: reverse("chiebukuro:question", args=[obj.question_id]) + f"#a{obj.pk}",
        },
        "item": {
            "model": Item, "owner": "owner", "label": "ゆずりあい", "photo": "items", "edited": False,
            "fields": [
                ("title", "品物の名前", "text", ITEM_TITLE_MAX_LENGTH, True, None),
                ("body", "説明", "textarea", ITEM_BODY_MAX_LENGTH, False, None),
                ("genre", "ジャンル", "select", None, True, list(Genre.choices)),
                region("region"),
                ("place", "受け渡しの場所", "text", 80, False, None),
            ],
            "back": lambda obj: reverse("chiebukuro:item", args=[obj.pk]),
        },
        "notice": {
            "model": Notice, "owner": "owner", "label": "募集・告知", "photo": "notices", "edited": False,
            "fields": [
                ("title", "タイトル", "text", ITEM_TITLE_MAX_LENGTH, True, None),
                body(NOTICE_BODY_MAX_LENGTH),
                region("region"),
                ("place", "場所", "text", 80, False, None),
                ("event_date", "日にち", "date", None, False, None),
                ("link", "リンク", "url", 500, False, None),
            ],
            "back": lambda obj: reverse("chiebukuro:notice", args=[obj.pk]),
        },
    }
    if kind not in specs:
        raise Http404
    return specs[kind]


@board_open
@login_required
def edit_mine(request, kind, pk):
    """自分の書きこみを直す (写真の差し替え・削除も)"""

    spec = _edit_spec(kind)
    obj = get_object_or_404(spec["model"], pk=pk, status=Status.PUBLISHED, **{spec["owner"]: request.user})
    error = ""
    values = {}
    for name, label, field_type, limit, required, choices in spec["fields"]:
        current = getattr(obj, name)
        if field_type == "checkbox":
            values[name] = bool(current)
        else:
            values[name] = current.isoformat() if field_type == "date" and current else (current or "")

    if request.method == "POST":
        cleaned = {}
        for name, label, field_type, limit, required, choices in spec["fields"]:
            value = (request.POST.get(name) or "").strip()
            if field_type == "checkbox":
                value = value == "yes"
            values[name] = value
            if error:
                continue
            if field_type == "checkbox":
                pass
            elif choices is not None and value not in {key for key, _ in choices}:
                error = f"{label}を選んでください。"
            elif required and not value:
                error = f"{label}を入力してください。"
            elif limit and len(value) > limit:
                error = f"{label}は{limit}文字までです。"
            elif field_type == "url" and value and not value.startswith(("https://", "http://")):
                error = "リンクは https:// から始まるURLを入れてください。"
            elif field_type == "date":
                try:
                    value = date.fromisoformat(value) if value else None
                except ValueError:
                    error = "日にちの形が正しくありません。"
            cleaned[name] = value
        photo_url = obj.photo_url
        if not error and request.FILES.get("photo"):
            photo_url, error = take_photo(request, spec["photo"])
        elif request.POST.get("remove_photo") == "yes":
            photo_url = ""
        if not error:
            for name, value in cleaned.items():
                setattr(obj, name, value)
            obj.photo_url = photo_url
            if spec["edited"]:
                obj.edited_at = timezone.now()
            obj.save()
            messages.success(request, f"{spec['label']}を直しました。")
            return redirect(spec["back"](obj))

    fields = [
        {"name": name, "label": label, "type": field_type, "limit": limit, "required": required, "choices": choices, "value": values[name]}
        for name, label, field_type, limit, required, choices in spec["fields"]
    ]
    return render(
        request,
        "chiebukuro/edit.html",
        {
            **board_context(request, {"post": "posts", "reply": "posts", "question": "questions", "answer": "questions", "item": "items", "notice": "notices"}[kind], current_region(request)),
            "obj": obj,
            "kind": kind,
            "kind_label": spec["label"],
            "fields": fields,
            "back_url": spec["back"](obj),
            "error": error,
        },
    )


@board_open
@require_POST
@login_required
def delete_mine(request, kind, pk):
    """質問・返信を消す (つぶやき・回答・ゆずりあい・告知は、それぞれの消すボタンがある)"""

    if kind == "question":
        question = get_object_or_404(Question, pk=pk, author=request.user, status=Status.PUBLISHED)
        if question.answers.filter(status=Status.PUBLISHED).exclude(author=request.user).exists():
            messages.error(request, "ほかの人の回答がついた質問は消せません。内容を直すか、どうしても消したいときは運営に連絡してください。")
            return redirect("chiebukuro:question", pk=pk)
        question.status = Status.HIDDEN
        question.save(update_fields=["status", "updated_at"])
        messages.success(request, "質問を消しました。")
        return redirect("chiebukuro:questions")
    if kind == "reply":
        reply = get_object_or_404(PostReply, pk=pk, author=request.user, status=Status.PUBLISHED)
        reply.status = Status.HIDDEN
        reply.save(update_fields=["status"])
        messages.success(request, "返信を消しました。")
        return redirect(reverse("chiebukuro:post", args=[reply.post_id]) + "#replies")
    raise Http404


def columns_visible(request):
    """コラムを見られるか: 運営はいつも。ほかの人は「コラムをみんなに見せる」がオンのときだけ"""

    return request.user.is_staff or BoardSettings.current().columns_open


@board_open
def column_list(request):
    """コラム・リンク集 (2026-12-13 Taro)。カテゴリーごとに並べる。運営には下書きも出る"""

    if not columns_visible(request):
        raise Http404
    columns = Column.objects.all()
    if not request.user.is_staff:
        columns = columns.filter(status=Column.Status.PUBLISHED)
    groups = []
    for value, label in Column.Category.choices:
        rows = [column for column in columns if column.category == value]
        if rows:
            groups.append({"label": label, "columns": rows})
    return render(
        request,
        "chiebukuro/columns.html",
        {**board_context(request, "columns"), "groups": groups, "columns_open": BoardSettings.current().columns_open},
    )


@board_open
def column_detail(request, pk):
    if not columns_visible(request):
        raise Http404
    column = get_object_or_404(Column, pk=pk)
    if column.status != Column.Status.PUBLISHED and not request.user.is_staff:
        raise Http404
    others = Column.objects.filter(category=column.category).exclude(pk=column.pk)
    if not request.user.is_staff:
        others = others.filter(status=Column.Status.PUBLISHED)
    return render(
        request,
        "chiebukuro/column.html",
        {
            **board_context(request, "columns"),
            "column": column,
            "links": list(column.links.all()),
            "others": list(others[:5]),
            "columns_open": BoardSettings.current().columns_open,
        },
    )

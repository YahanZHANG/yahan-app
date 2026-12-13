"""掲示板の表示用: 「3時間前」などの時間、アイコンの頭文字と色"""

from django import template
from django.utils import timezone


register = template.Library()


@register.filter
def ago(value):
    if not value:
        return ""
    now = timezone.now()
    seconds = (now - value).total_seconds()
    if seconds < 60:
        return "たった今"
    if seconds < 3600:
        return f"{int(seconds // 60)}分前"
    if seconds < 86400:
        return f"{int(seconds // 3600)}時間前"
    # 1日より前は「6日前」ではなく日付で (2026-11-16 Taro)
    local = timezone.localtime(value)
    if local.year == timezone.localtime(now).year:
        return f"{local.month}月{local.day}日"
    return f"{local.year}年{local.month}月{local.day}日"


@register.filter
def initial(name):
    name = (name or "").strip()
    return name[:1].upper() if name else "?"


@register.filter
def avatar(user_id):
    """ユーザーごとに決まった色 (8色)"""
    try:
        return f"cb-av{int(user_id or 0) % 8}"
    except (TypeError, ValueError):
        return "cb-av0"


def _board_profile(context, user):
    """1回の表示で同じ人のプロフィールを何度も読まないように、request にためておく"""

    from chiebukuro.models import BoardProfile

    request = context.get("request")
    cache = getattr(request, "_cb_faces", None) if request is not None else None
    if cache is None:
        cache = {}
        if request is not None:
            request._cb_faces = cache
    if user.pk not in cache:
        cache[user.pk] = BoardProfile.objects.filter(user_id=user.pk).only(
            "avatar_kind", "avatar_parts", "photo_url", "region"
        ).first()
    return cache[user.pk]


@register.simple_tag(takes_context=True)
def face(context, user, name=""):
    """アイコンの中身: 写真・イラスト・名前の1文字 (.cb-av の中に入れる)"""

    from django.utils.html import escape
    from django.utils.safestring import mark_safe

    from chiebukuro import avatar as avatar_art

    profile = _board_profile(context, user) if getattr(user, "pk", None) else None
    if profile and profile.avatar_kind == "photo" and profile.photo_url:
        return mark_safe(f'<img src="{escape(profile.photo_url)}" alt="" loading="lazy">')
    if profile and profile.avatar_kind == "illust":
        return mark_safe(avatar_art.svg(profile.avatar_parts))
    return initial(name)


@register.simple_tag(takes_context=True)
def home_region(context, user):
    """名前の横に小さく出す、その人の住んでいる地域 (運営と、地域をえらんでいない人は出さない)"""

    from django.utils.html import escape
    from django.utils.safestring import mark_safe

    from chiebukuro.models import BOARD_REGION_CHOICES

    if not getattr(user, "pk", None) or user.is_staff:
        return ""
    profile = _board_profile(context, user)
    label = dict(BOARD_REGION_CHOICES).get(profile.region, "") if profile else ""
    if not label:
        return ""
    return mark_safe(f'<span class="cb-home-region" title="住んでいる地域">📍{escape(label)}</span>')


@register.filter
def column_body(text):
    """コラムの本文: 空行で段落、「## 」は見出し、「- 」は箇条書き。URL はリンクに (HTML は書けない)"""

    from django.utils.html import escape, urlize
    from django.utils.safestring import mark_safe

    def inline(line):
        return urlize(escape(line), nofollow=True).replace("<a ", '<a target="_blank" rel="noopener nofollow" ', 1) if "http" in line else escape(line)

    html = []
    for block in (text or "").replace("\r\n", "\n").split("\n\n"):
        lines = [line.strip() for line in block.strip().split("\n") if line.strip()]
        items = []
        paragraph = []

        def flush():
            if items:
                html.append("<ul>" + "".join(f"<li>{item}</li>" for item in items) + "</ul>")
                items.clear()
            if paragraph:
                html.append("<p>" + "<br>".join(paragraph) + "</p>")
                paragraph.clear()

        for line in lines:
            if line.startswith("## "):
                flush()
                html.append(f"<h2>{escape(line[3:])}</h2>")
            elif line.startswith("- "):
                if paragraph:
                    flush()
                items.append(inline(line[2:]))
            else:
                if items:
                    flush()
                paragraph.append(inline(line))
        flush()
    return mark_safe("\n".join(html))

"""
通信量 (Render の outbound bandwidth) を減らすためのボット対策。

- AI の学習用クローラーや SEO 調査ボットは、Yapp の利用者に何も返さないのに
  ページを片っ端から取りに来るので、小さな 403 だけを返す。
  (robots.txt を守らないボットもいるので、User-Agent でも止める)
- Google / Bing などの検索エンジンと、LINE・X・Facebook などの
  リンクのプレビュー (カード表示) は今までどおり通す。
"""

import re

from django.http import HttpResponse


# 止めるボット (User-Agent に含まれる名前)
BLOCKED_BOTS = [
    # AI の学習・収集
    "GPTBot",
    "ChatGPT-User",
    "OAI-SearchBot",
    "ClaudeBot",
    "Claude-Web",
    "anthropic-ai",
    "CCBot",
    "Bytespider",
    "Amazonbot",
    "meta-externalagent",
    "meta-externalfetcher",
    "PerplexityBot",
    "Google-Extended",
    "Applebot-Extended",
    "cohere-ai",
    "Diffbot",
    "ImagesiftBot",
    "Timpibot",
    "omgili",
    "YouBot",
    # SEO 調査・その他の大量クローラー
    "AhrefsBot",
    "SemrushBot",
    "MJ12bot",
    "DotBot",
    "PetalBot",
    "DataForSeoBot",
    "BLEXBot",
    "Barkrowler",
    "SeekportBot",
    "serpstatbot",
    "YandexBot",
    "Baiduspider",
    "Sogou",
]

BLOCKED_BOT_PATTERN = re.compile(
    "|".join(re.escape(name) for name in BLOCKED_BOTS),
    re.IGNORECASE,
)


def is_blocked_bot(user_agent):
    return bool(user_agent) and bool(BLOCKED_BOT_PATTERN.search(user_agent))


class BlockHeavyBotsMiddleware:
    """上のボットには、ページも画像も返さずに小さな 403 だけを返す。"""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path != "/robots.txt" and is_blocked_bot(
            request.META.get("HTTP_USER_AGENT", "")
        ):
            return HttpResponse(status=403)
        return self.get_response(request)


def robots_txt(request):
    lines = []
    for name in BLOCKED_BOTS:
        lines += [f"User-agent: {name}", "Disallow: /", ""]
    lines += [
        "User-agent: *",
        "Disallow: /admin/",
        "Disallow: /analytics/",
        "Disallow: /accounts/",
        "Disallow: /swiss-board-old/",
        "Disallow: /pre-survey/",
        "",
    ]
    response = HttpResponse("\n".join(lines), content_type="text/plain; charset=utf-8")
    response["Cache-Control"] = "public, max-age=86400"
    return response

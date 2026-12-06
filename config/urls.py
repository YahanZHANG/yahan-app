from . import bots, pwa
from news import push_views

from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from portal.views import (
    PortalPasswordChangeView,
    YappPasswordChangeDoneView,
)
from portal.forms import YappAuthenticationForm
from portal.admin_search import admin_search
from washoku.admin_featured import featured_admin


urlpatterns = [
    # 管理画面全体の検索 (admin/ より前に置く)
    path(
        "admin/search/",
        admin_search,
        name="admin_search",
    ),

    # スイスで和食: HOMEの「注目」の管理
    path(
        "admin/washoku/featured/",
        featured_admin,
        name="washoku_featured_admin",
    ),

    path(
        "admin/",
        admin.site.urls,
    ),

    path(
        "password/change/",
        PortalPasswordChangeView.as_view(),
        name="password_change",
    ),

    path(
        "password/change/done/",
        YappPasswordChangeDoneView.as_view(
            template_name="registration/password_change_done.html",
        ),
        name="password_change_done",
    ),

    path(
        "accounts/login/",
        auth_views.LoginView.as_view(
            template_name=(
                "registration/login.html"
            ),
            authentication_form=(
                YappAuthenticationForm
            ),
            redirect_authenticated_user=True,
        ),
        name="login",
    ),


    path(
        "accounts/logout/",
        auth_views.LogoutView.as_view(
            next_page="/",
        ),
        name="logout",
    ),


    # =====================================================
    # Password reset
    # =====================================================

    path(
        "accounts/password_reset/",
        auth_views.PasswordResetView.as_view(
            template_name="registration/password_reset_form.html",
            email_template_name="registration/password_reset_email.html",
            subject_template_name="registration/password_reset_subject.txt",
        ),
        name="password_reset",
    ),

    path(
        "accounts/password_reset/done/",
        auth_views.PasswordResetDoneView.as_view(
            template_name="registration/password_reset_done.html",
        ),
        name="password_reset_done",
    ),

    path(
        "accounts/reset/<uidb64>/<token>/",
        auth_views.PasswordResetConfirmView.as_view(
            template_name="registration/password_reset_confirm.html",
        ),
        name="password_reset_confirm",
    ),

    path(
        "accounts/reset/done/",
        auth_views.PasswordResetCompleteView.as_view(
            template_name="registration/password_reset_complete.html",
        ),
        name="password_reset_complete",
    ),

    # =====================================================
    # News Push
    # =====================================================

    path(
        "news/notifications/",
        push_views.push_settings,
        name="news_push_settings",
    ),

    path(
        "news/push/subscribe/",
        push_views.subscribe,
        name="news_push_subscribe",
    ),

    path(
        "news/push/unsubscribe/",
        push_views.unsubscribe,
        name="news_push_unsubscribe",
    ),

    path(
        "news/push/options/",
        push_views.push_options,
        name="news_push_options",
    ),

    path(
        "travel/",
        include(
            "travel.urls",
            namespace="travel",
        ),
    ),

    path(
        "feeding/",
        include(
            "feeding.urls",
            namespace="feeding",
        ),
    ),

    path(
        "games/",
        include(
            "games.urls",
            namespace="games",
        ),
    ),

    path(
        "vaccination/",
        include(
            "vaccination.urls",
            namespace="vaccination",
        ),
    ),

    path(
        "colorcheck/",
        include(
            "colorcheck.urls",
            namespace="colorcheck",
        ),
    ),

    path(
        "recipes/",
        include(
            "recipes.urls",
            namespace="recipes",
        ),
    ),

    path(
        "washoku/",
        include(
            "washoku.urls",
            namespace="washoku",
        ),
    ),

    path(
        "news/",
        include(
            "news.urls",
            namespace="news",
        ),
    ),

    # 事前アンケート
    path(
        "pre-survey/",
        include(
            "pre_survey.urls",
            namespace="pre_survey",
        ),
    ),

    path(
        "analytics/",
        include(
            "usage_analytics.urls",
            namespace="usage_analytics",
        ),
    ),

    path(
        "board/",
        include("board.urls"),
    ),

    path(
        "chat/",
        include("chat.urls"),
    ),


    # =====================================================
    # PWA
    # =====================================================

    path(
        "manifest.webmanifest",
        pwa.manifest,
        name="pwa_manifest",
    ),

    path(
        "robots.txt",
        bots.robots_txt,
        name="robots_txt",
    ),

    path(
        "favicon.ico",
        pwa.favicon,
        name="favicon",
    ),

    path(
        "service-worker.js",
        pwa.service_worker,
        name="pwa_service_worker",
    ),

    # =====================================================
    # Portal
    # =====================================================
    
    path(
        "",
        include("portal.urls"),
    ),

    # =====================================================
    # Scheduler
    # =====================================================
    
    path(
        "events/",
        include(
            "event_scheduler.urls"
        ),
    ),

    # =====================================================
    # Swiss Board
    # =====================================================
    
    # 新しい掲示板「スイス生活の知恵袋」
    path("swiss-board/", include("chiebukuro.urls", namespace="chiebukuro")),

    # 以前の下書きの掲示板 (運営だけが見る。新しい掲示板の公開後に片付ける)
    path(
        "swiss-board-old/",
        include(
            "swiss_board.urls",
            namespace="swiss_board",
        ),
    ),

    # =====================================================
    # Outings
    # =====================================================
    
    path("outings/", include("outings.urls")),

]
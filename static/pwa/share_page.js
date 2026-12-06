/*
 * 「このページを共有」ボタン ([data-yapp-share])。
 * ホーム画面のアプリにはアドレスバーがなく、URL をコピーして友だちに送れない (2026-12-06 友人の声)。
 * ボタンは各アプリのヘッダー (includes/yapp_switcher.html) にあり、ホーム画面のアプリで開いたときだけ出る。
 * 端末の共有メニュー (LINE・メッセージ・コピーなど) を開く。ないときはリンクをコピーして「コピーしました」。
 * ほかのボタンでも data-yapp-share="URL" を付ければ、そのURLを共有できる。
 */
(function () {
    "use strict";

    // 共有に要らない URL の付け足し (管理者のプレビューなど) を外す
    var DROP = ["popup_preview", "beacon", "openExternalBrowser"];

    function pageUrl() {
        var url = new URL(window.location.href);
        DROP.forEach(function (key) { url.searchParams.delete(key); });
        Array.from(url.searchParams.keys()).forEach(function (key) {
            if (key.indexOf("utm_") === 0) url.searchParams.delete(key);
        });
        return url.toString();
    }

    function pageTitle() {
        var og = document.querySelector('meta[property="og:title"]');
        return (og && og.content) || document.title || "Yapp";
    }

    var toast;
    var timer;
    function say(text) {
        if (!toast) {
            toast = document.createElement("p");
            toast.className = "yapp-toast";
            toast.setAttribute("role", "status");
            toast.setAttribute("aria-live", "polite");
            document.body.appendChild(toast);
        }
        toast.textContent = text;
        toast.classList.add("is-on");
        clearTimeout(timer);
        timer = setTimeout(function () { toast.classList.remove("is-on"); }, 2200);
    }

    function copyOld(text) {
        // 古いブラウザ向け: 見えない入力欄に入れてコピー
        var box = document.createElement("textarea");
        box.value = text;
        box.setAttribute("readonly", "");
        box.style.position = "fixed";
        box.style.opacity = "0";
        document.body.appendChild(box);
        box.select();
        box.setSelectionRange(0, text.length);
        var ok = false;
        try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
        box.remove();
        return ok;
    }

    function copy(url) {
        function fallback() {
            if (copyOld(url)) say("リンクをコピーしました");
            else window.prompt("このリンクをコピーしてください", url);
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(url).then(function () { say("リンクをコピーしました"); }, fallback);
        } else {
            fallback();
        }
    }

    document.addEventListener("click", function (event) {
        var button = event.target.closest && event.target.closest("[data-yapp-share]");
        if (!button) return;
        event.preventDefault();
        var url = button.getAttribute("data-yapp-share") || pageUrl();
        var title = button.getAttribute("data-yapp-share-title") || pageTitle();
        if (navigator.share) {
            navigator.share({ title: title, url: url }).catch(function (error) {
                // 閉じただけ (AbortError) なら何もしない。共有できなかったときはコピー
                if (!error || error.name !== "AbortError") copy(url);
            });
            return;
        }
        copy(url);
    });
})();

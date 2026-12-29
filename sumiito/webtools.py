"""Brave search and confirmed, bounded retrieval of public text pages."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import threading
import time
from concurrent.futures import Future, wait
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urlencode, urlsplit

from .tool_safety import Approve, Check, display, redact, require

BRAVE = "https://api.search.brave.com/res/v1/web/search"
_MAX_BODY = 1_500_000
_MAX_TEXT = 14000


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.title = []
        self.in_title = False
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"style", "script", "noscript", "template", "svg"}:
            self.hidden += 1
        elif tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if tag in {"style", "script", "noscript", "template", "svg"}:
            self.hidden = max(0, self.hidden - 1)
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if not self.hidden and data.strip():
            (self.title if self.in_title else self.parts).append(data.strip())


def _url(url: str):
    if not isinstance(url, str) or len(url) > 4096 or re.search(r"[\s\\\x00-\x1f]", url):
        raise ValueError("正しい公開ページの URL を指定してください。")
    parts = urlsplit(url)
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        or "%" in parts.hostname
        or parts.username is not None
        or parts.port not in (None, 443 if parts.scheme == "https" else 80)
        or redact(unquote(url)) != unquote(url)
    ):
        raise ValueError("認証情報のない公開 HTTP / HTTPS URL（標準ポート）だけを取得できます。")
    return parts


def _public_ip(host: str, port: int) -> str:
    # Validate the entire answer, and connect to the chosen numeric address
    # without a second hostname lookup. Keep the original hostname for TLS.
    addresses = [
        ipaddress.ip_address(r[4][0]) for r in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ]
    if not addresses or any(
        not ip.is_global
        or ip.is_multicast
        or ip.is_reserved
        or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))
        for ip in addresses
    ):
        raise ValueError("ローカルまたは非公開アドレスは取得できません。")
    return str(addresses[0])


def _transport(url: str, check: Check, key: str | None) -> tuple[str, str]:
    parts = _url(url)
    host = parts.hostname.encode("idna").decode("ascii")
    secure = parts.scheme == "https"
    port = 443 if secure else 80
    target = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
    if parts.query:
        target += "?" + quote(parts.query, safe="?/%:@!$&'()*+,;=-._~")
    headers = {"User-Agent": "Sumiito/1.0", "Accept": "text/html,text/plain,application/xhtml+xml"}
    if key is not None:
        if not url.startswith(BRAVE + "?"):
            raise ValueError("検索サービスの送信先が無効です。")
        headers.update({"Accept": "application/json", "X-Subscription-Token": key})
    conn = http.client.HTTPConnection(host, port, timeout=10)
    try:
        check()
        ip = _public_ip(host, port)
        check()
        conn.sock = socket.create_connection((ip, port), timeout=10)
        if secure:
            conn.sock = ssl.create_default_context().wrap_socket(conn.sock, server_hostname=host)
        check()
        conn.request("GET", target, headers=headers)
        with conn.getresponse() as response:
            if response.status != 200:
                hint = "。転送先は自動取得しません" if 300 <= response.status < 400 else ""
                raise RuntimeError(f"Web 取得に失敗しました (HTTP {response.status}){hint}。")
            kind = response.headers.get_content_type()
            if kind not in (
                {"application/json"} if key else {"text/html", "text/plain", "application/xhtml+xml"}
            ):
                raise ValueError("テキスト形式のページではありません。")
            data = bytearray()
            while chunk := response.read(65536):
                check()
                data.extend(chunk)
                if len(data) > _MAX_BODY:
                    raise ValueError("取得上限（1.5 MB）を超えたため中断しました。")
            charset = response.headers.get_content_charset() or "utf-8"
            try:
                return kind, data.decode(charset, errors="replace")
            except LookupError:
                return kind, data.decode("utf-8", errors="replace")
    except (OSError, http.client.HTTPException) as exc:
        raise RuntimeError(
            f"Web 取得に失敗しました。通信を確認してください ({type(exc).__name__})。"
        ) from None
    finally:
        conn.close()


def _get(url: str, check: Check, *, key: str | None = None) -> tuple[str, str]:
    """Bound DNS and slow reads independently of the socket inactivity timeout."""
    result = Future()
    cancelled = threading.Event()

    def guard():
        if cancelled.is_set():
            raise RuntimeError("Web 取得は中断されました。")

    def worker():
        try:
            result.set_result(_transport(url, guard, key))
        except Exception as error:
            result.set_exception(error)

    check()
    deadline = time.monotonic() + 30
    threading.Thread(target=worker, daemon=True, name="sumiito-web").start()
    try:
        while not wait([result], timeout=0.1).done:
            check()
            if time.monotonic() >= deadline:
                raise TimeoutError("Web 取得が時間切れになりました。")
        check()
        return result.result()
    finally:
        cancelled.set()


def _source(title: str, url: str) -> dict:
    return {
        "title": redact(title)[:300] or url,
        "url": url,
        "at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def fetch(url: str, approve: Approve, check: Check) -> dict:
    _url(url)
    require(
        approve,
        check,
        "fetch_page",
        f"次のサイトへ GET を送信します。転送は追跡しません。\n{display(url)}",
    )
    kind, text = _get(url, check)
    title = ""
    if kind != "text/plain":
        page = _Page()
        page.feed(text)
        page.close()
        title = " ".join(page.title)
        text = "\n".join(page.parts)
    if not text.strip():
        raise ValueError("取得したページに読める本文がありません。")
    source = _source(title, url)
    body = redact(text)
    if len(body) > _MAX_TEXT:
        body = body[:_MAX_TEXT] + "\n…（以下省略）"
    return {"text": f"{source['title']}  {url}  {source['at']}\n{body}", "sources": [source]}


def search(query: str, approve: Approve, check: Check) -> dict:
    key = os.environ.get("BRAVE_SEARCH_API_KEY", "").strip()
    if not key:
        raise ValueError(
            "未検索です。Brave Search API の BRAVE_SEARCH_API_KEY を環境変数に設定してください。"
        )
    if (
        not isinstance(query, str)
        or not query.strip()
        or len(query) > 300
        or redact(query) != query
        or re.search(
            r"[\r\n\\{}]|(?:^|[\s=])(?:\.{0,2}|~|[A-Za-z]:)/|.{1,100}/[\w.-]+\.[a-zA-Z]{1,8}\b", query
        )
    ):
        raise ValueError("コード、パス、認証情報を含まない短い検索語を指定してください。")
    require(
        approve,
        check,
        "web_search",
        f"Brave Search API へ送信します（契約に応じて課金）。\n{BRAVE}\n検索語  {display(query)}",
    )
    _, result = _get(
        BRAVE + "?" + urlencode({"q": query, "count": 5, "text_decorations": "false"}), check, key=key
    )
    try:
        items = json.loads(result).get("web", {}).get("results", [])
        if not isinstance(items, list):
            raise TypeError()
    except (AttributeError, TypeError, ValueError):
        raise RuntimeError("Brave Search API の応答を読み取れません。") from None
    sources, entries = [], []
    for item in items[:5]:
        if not isinstance(item, dict):
            continue
        try:
            _url(item.get("url"))
        except ValueError:
            continue
        source = _source(str(item.get("title", "")), item["url"])
        sources.append(source)
        entries.append(
            f"[{len(sources)}] {source['title']}  {source['url']}  {source['at']}\n"
            + redact(str(item.get("description", "")))[:600]
        )
    if not entries:
        return {"text": "検索結果がありません。内容は未確認です。", "sources": []}
    return {"text": "検索結果の抜粋（ページ本文は未取得）\n" + "\n\n".join(entries), "sources": sources}


def probe_search(approve: Approve, check: Check) -> str:
    result = search("Brave Search", approve, check)
    return f"Brave Search API に接続できました。検索結果 {len(result['sources'])} 件。"

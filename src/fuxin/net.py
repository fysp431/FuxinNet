"""网络层：连通性探测 + 门户跳转链解析。

两个关键点（历史 bug 的经验，必须保持）：
1. 完全不走系统代理。这里用 ``http.client`` 直连，天然绕过 IE/WinINET 代理设置，
   避免"断网了但代理还能访问探测域名"导致误判在线。
2. 认证页参数在 302 链 + 200 HTML(JS/meta 跳转) 里，必须手工跟随，最多 6 跳。

探测口径（URL / 预期状态 / 预期响应特征，三者同时满足才算在线）：
- gstatic: ``connectivitycheck.gstatic.com/generate_204`` → 204，空响应
- msft:    ``www.msftconnecttest.com/connecttest.txt``  → 200，正文含 Microsoft Connect Test
- apple:   ``captive.apple.com/hotspot-detect.html``    → 200，正文含 Success
（注意：apple 的探测页返回的是 200 + Success，不是 204，历史实现按 204 判断会恒失败。）
"""

from __future__ import annotations

import http.client
import os
import queue
import re
import ssl
import threading
import time
import urllib.parse
from dataclasses import dataclass, field

DEFAULT_PORTAL_HOST = "172.16.9.11"
MAX_HOPS = 6
PROBE_BODY_LIMIT = 512
HTML_LIMIT = 128 * 1024
PROBE_TIMEOUT = 5.0

# (名称, URL, 预期状态码, 正文必须包含的特征)
_PROBES = (
    ("gstatic", "http://connectivitycheck.gstatic.com/generate_204", 204, ""),
    (
        "msft",
        "http://www.msftconnecttest.com/connecttest.txt",
        200,
        "Microsoft Connect Test",
    ),
    ("apple", "http://captive.apple.com/hotspot-detect.html", 200, "Success"),
)

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

_RE_JS_JUMP = re.compile(
    r"""(?:location(?:\.href)?|window\.location|top\.location)\s*=\s*['"(]([^'")\s]+)"""
)
_RE_META_JUMP = re.compile(
    r"""(?i)http-equiv=["']?refresh["']?[^>]*url\s*=\s*['"]?([^'"\s>]+)"""
)

_SSL_LOCK = threading.Lock()
_SSL_CONTEXTS: dict[bool, ssl.SSLContext] = {}


def _ssl_context(insecure: bool) -> ssl.SSLContext:
    """按需缓存 SSLContext：仅门户主机允许放宽证书校验。"""
    with _SSL_LOCK:
        context = _SSL_CONTEXTS.get(insecure)
        if context is None:
            context = ssl.create_default_context()
            if insecure:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
            _SSL_CONTEXTS[insecure] = context
        return context


def _is_portal_host(host: str) -> bool:
    portal = portal_host().strip().lower()
    if "://" in portal:
        portal = urllib.parse.urlsplit(portal).hostname or ""
    else:
        portal = portal.split("/", 1)[0]
        if portal.startswith("["):
            portal = portal[1:].split("]", 1)[0]
        elif ":" in portal:
            portal = portal.split(":", 1)[0]
    host = host.lower()
    return host == portal or host in ("localhost", "127.0.0.1", "::1")


def _diag(logger, message: str) -> None:
    """输出运行数据；logger 允许为空（自测/工具场景）。"""
    if logger is not None:
        logger.log("[数据] " + message)


def portal_host() -> str:
    """认证服务器地址（允许通过环境变量覆盖，方便本地自测）。"""
    return os.environ.get("FUXIN_PORTAL_HOST", DEFAULT_PORTAL_HOST)


@dataclass
class Response:
    status: int = 0
    headers: dict = field(default_factory=dict)
    body: bytes = b""
    error: str = ""

    @property
    def location(self) -> str:
        return self.headers.get("location", "")

    def text(self, encoding: str = "utf-8") -> str:
        return self.body.decode(encoding, "replace")


def http_request(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict | None = None,
    timeout: float = 5.0,
    max_bytes: int = HTML_LIMIT,
) -> Response:
    """不跟随重定向、不使用代理的单次请求。"""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError as exc:
        return Response(error=f"URL 无效: {exc}")
    if not parts.scheme or not parts.hostname:
        return Response(error="URL 无效")
    scheme = parts.scheme.lower()
    host = parts.hostname
    try:
        port = parts.port
    except ValueError as exc:
        return Response(error=f"端口无效: {exc}")
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query

    request_headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "*/*",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Connection": "close",
    }
    if headers:
        request_headers.update(headers)

    kwargs = {"timeout": timeout}
    if scheme == "https":
        # 校园门户常见自签证书：仅对配置的门户主机/本机放宽校验，
        # 跟随跳转链访问的外部 HTTPS 主机保持正常证书与主机名校验。
        context = _ssl_context(not _is_portal_host(host))
        conn = http.client.HTTPSConnection(host, port, context=context, **kwargs)
    else:
        conn = http.client.HTTPConnection(host, port, **kwargs)

    try:
        conn.request(method, path, body=body, headers=request_headers)
        raw = conn.getresponse()
        data = b"" if method == "HEAD" else raw.read(max_bytes)
        head = {k.lower(): v for k, v in raw.getheaders()}
        return Response(status=raw.status, headers=head, body=data)
    except Exception as exc:  # 网络异常统一降级为 error 字段
        return Response(error=f"{type(exc).__name__}: {exc}")
    finally:
        try:
            conn.close()
        except Exception:
            pass


# ---------------------------------------------------------------- 连通性探测
def _probe(url: str, want_status: int, want_body: str = "") -> tuple[bool, str]:
    """返回 (是否在线, 判定原因)；原因用于日志排查。"""
    resp = http_request(url, timeout=PROBE_TIMEOUT, max_bytes=PROBE_BODY_LIMIT)
    if resp.error:
        return False, f"错误={resp.error[:60]}"
    location = resp.location
    if location and (portal_host() in location or "eportal" in location.lower()):
        return False, "被重定向到认证页"
    if resp.status != want_status:
        return False, f"状态={resp.status}/期望{want_status}"
    if want_body and want_body not in resp.text("utf-8"):
        return False, "响应特征不匹配"
    return True, "匹配"


def _probe_timed(
    name: str, url: str, want_status: int, want_body: str
) -> tuple[str, bool, str, int]:
    """执行单个探测，返回 (名称, 是否在线, 原因, 耗时毫秒)。"""
    started = time.monotonic()
    try:
        ok, reason = _probe(url, want_status, want_body)
    except Exception as exc:  # 探测内部异常只影响本源
        ok, reason = False, f"异常={type(exc).__name__}"
    return name, ok, reason, int((time.monotonic() - started) * 1000)


def check_online(logger=None, stop=None) -> bool:
    """多源并发探测，任一源通过即判在线；全失败才判离线。

    三个源并发而不是串行，最坏耗时从 3×PROBE_TIMEOUT 降到约 PROBE_TIMEOUT，
    保证低于 10 秒的最小检测间隔（否则 10 秒/次的节奏会漂移）。
    线程用 daemon：探测超时不会拖住程序退出，也无法被强制取消，结果被忽略即可。

    每个源都输出一行运行数据（耗时 / 状态 / 失败原因），方便事后定位
    "到底是真的断网、还是某个探测源被墙/被劫持"。
    """
    results: list[str] = []
    outcomes: queue.Queue[tuple[str, bool, str, int]] = queue.Queue()
    threads: list[threading.Thread] = []

    if stop is not None and stop.is_set():
        _diag(logger, "连通性探测被停止请求中断")
        return False

    for name, url, want_status, want_body in _PROBES:
        thread = threading.Thread(
            target=lambda n=name, u=url, ws=want_status, wb=want_body: outcomes.put(
                _probe_timed(n, u, ws, wb)
            ),
            name=f"fuxin-probe-{name}",
            daemon=True,
        )
        threads.append(thread)
        thread.start()

    online = False
    while len(results) < len(threads):
        if stop is not None and stop.is_set():
            break
        try:
            name, ok, reason, cost = outcomes.get(timeout=0.1)
        except queue.Empty:
            continue
        results.append(f"{name}={'OK' if ok else reason}({cost}ms)")
        if ok:
            online = True
            break

    result_text = " ".join(results) if results else "（无结果）"
    if online:
        if stop is not None and stop.is_set():
            _diag(logger, f"连通性探测 {result_text} → 已停止，忽略结果")
            return False
        _diag(logger, f"连通性探测 {result_text} → 在线")
        return True
    if stop is not None and stop.is_set():
        _diag(logger, f"连通性探测 {result_text} → 已停止，忽略结果")
        return False
    _diag(logger, f"连通性探测 {result_text} → 离线")
    return False


# ---------------------------------------------------------------- 跳转链解析
def url_host(url: str) -> str:
    if "//" in url:
        rest = url.split("//", 1)[1]
        return rest.split("/", 1)[0].split("?", 1)[0]
    return portal_host()


def resolve_url(url: str, base: str) -> str:
    url = url.strip().strip("'\"")
    if url.startswith("http://") or url.startswith("https://"):
        return url
    # urljoin 统一处理相对路径、协议相对 URL、绝对路径与 https 协议继承
    return urllib.parse.urljoin(base.strip(), url)


def is_auth_page(url: str) -> bool:
    lowered = url.lower()
    if "index.jsp" not in lowered and "eportal" not in lowered:
        return False
    if "?" not in url:
        return False
    query = url.split("?", 1)[1]
    return len(query) > 8


def extract_jump(html: str, base: str) -> str:
    match = _RE_JS_JUMP.search(html)
    if match:
        return resolve_url(match.group(1), base)
    match = _RE_META_JUMP.search(html)
    if match:
        return resolve_url(match.group(1), base)
    return ""


def follow_chain(
    url: str, logger, depth: int = 0, stop=None, on_url=None
) -> str:
    """跟随 302 链与 200 页面的 JS/meta 跳转，返回认证页 URL（找不到返回空串）。

    ``on_url`` 可选：每访问一个 URL 回调一次，用于认证失败时落盘跳转链。
    """
    if depth > MAX_HOPS or not url:
        return ""
    if stop is not None and stop.is_set():
        return ""
    if on_url is not None:
        on_url(url)
    started = time.monotonic()
    resp = http_request(url, timeout=5.0, max_bytes=HTML_LIMIT)
    cost = int((time.monotonic() - started) * 1000)
    if resp.error or resp.status == 0:
        _diag(
            logger,
            f"跳转深度{depth} 请求失败 url={url[:80]} 用时={cost}ms "
            f"err={resp.error[:80]}",
        )
        return ""

    if resp.status == 200:
        html = resp.text("utf-8")
        target = extract_jump(html, url)
        if not target:
            _diag(
                logger,
                f"跳转深度{depth} 200 无跳转 url={url[:60]} "
                f"长度={len(html)} 用时={cost}ms",
            )
            return ""
        _diag(logger, f"跳转深度{depth} HTML跳转 → {target}")
        if is_auth_page(target):
            return target
        return follow_chain(target, logger, depth + 1, stop, on_url)

    location = resp.location
    _diag(
        logger,
        f"跳转深度{depth} {resp.status} url={url[:60]} 用时={cost}ms location={location[:120]}",
    )
    if not location or resp.status < 300 or resp.status >= 400:
        return ""
    location = resolve_url(location, url)
    if not (location.startswith("http://") or location.startswith("https://")):
        return ""
    if is_auth_page(location):
        return location
    return follow_chain(location, logger, depth + 1, stop, on_url)


def find_portal_url(logger, stop=None, on_url=None) -> str:
    """依次尝试三个入口，返回带参数的认证页 URL。"""
    host = portal_host()
    entries = [
        "http://123.123.123.123",
        f"http://{host}/",
        "http://www.msftconnecttest.com/redirect",
    ]
    for entry in entries:
        if stop is not None and stop.is_set():
            return ""
        _diag(logger, f"尝试门户入口：{entry[:80]}")
        found = follow_chain(entry, logger, 0, stop, on_url)
        if found:
            return found
    return ""

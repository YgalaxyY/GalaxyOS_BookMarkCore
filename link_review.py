"""Bounded, read-only review of untrusted public HTTP(S) URLs.

The returned strings are untrusted *data*, including text resembling instructions
or markup. Callers must escape them when displaying HTML. ``content_sha256`` is
SHA-256 of the retained decoded response bytes (a prefix when truncated), not of
the extracted text. ``repo_archived`` is present only after a successful public
GitHub API lookup. No bot configuration, credentials or environment are read.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import ipaddress
import json
import math
import re
import socket
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
from time import monotonic
from urllib.parse import parse_qsl, unquote, urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver
from yarl import URL

__all__ = ["review_url"]

_MAX_TEXT = 16_000
_REDIRECTS = {301, 302, 303, 307, 308}
_LOCAL_SUFFIXES = (".localhost", ".local", ".localdomain", ".internal", ".lan", ".home", ".home.arpa")
_DOWNLOAD = re.compile(r"\.(?:pdf|zip|tar|tgz|gz|bz2|xz|7z|rar|zst|epub|docx?|xlsx?|pptx?)(?:$|[\"';])", re.I)
_SECRET_KEY = re.compile(
    r"token|secret|password|passwd|credential|signature|authorization|"
    r"(?:^|[_\W])(?:auth|key|sig|jwt|session|code)(?:$|[_\W])|"
    r"(?:api|access|private|client)key|"
    r"^(?:clientsecret|sessionid|sessionkey|keypairid|policy|oauth|sso)$",
    re.I,
)
_CHALLENGE = re.compile(
    r"verify (?:that )?you(?: are|'re) (?:a )?human|check(?:ing)? your browser|"
    r"performing security verification|security verification required|"
    r"enable javascript and cookies to continue|attention required|"
    r"access denied|request (?:has been )?blocked|blocked by robots|"
    r"robots?\.txt.{0,40}(?:denied|blocked|disallow)|"
    r"automated (?:access|requests).{0,30}(?:prohibited|blocked)|"
    r"подтвердите.{0,20}(?:вы человек|не робот)|доступ запрещ[её]н",
    re.I,
)
_LOGIN = re.compile(r"^(?:sign[ -]?in|log[ -]?in|вход)(?:\b|\s)|(?:sign[ -]?in|log[ -]?in) (?:to continue|is required)", re.I)
_JS_SHELL = re.compile(r"(?:enable|requires?|need).{0,25}javascript|javascript.{0,25}(?:required|disabled)", re.I)


class _Failure(Exception):
    def __init__(self, status: str, reason: str):
        self.status = status
        self.reason = reason
        super().__init__(reason)  # Never include an untrusted URL/DNS error.


def _reject(reason: str) -> None:
    raise _Failure("rejected", reason)


def _public_ip(value: str):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        _reject("unsafe_dns_address")
    if (
        "%" in value
        or not address.is_global
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
        or (address.version == 6 and (
            address.ipv4_mapped is not None
            or address.sixtofour is not None
            or address.teredo is not None
            or address in ipaddress.ip_network("64:ff9b::/96")
            or address in ipaddress.ip_network("64:ff9b:1::/48")
        ))
    ):
        _reject("non_public_address")
    return address


def _check_host(host: str) -> None:
    host = host.lower().rstrip(".")
    if not host or host in {"localhost", "localhost.localdomain", "local", "ip6-localhost"} or host.endswith(_LOCAL_SUFFIXES):
        _reject("local_host")
    if "%" in host:
        _reject("scoped_address")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        # Reject legacy integer/octal/hex IPv4 syntax before aiohttp/socket can
        # interpret it differently. Other names still undergo guarded DNS.
        if re.fullmatch(r"(?:0x[0-9a-f]+|[0-9]+)(?:\.(?:0x[0-9a-f]+|[0-9]+)){0,3}", host):
            _reject("ambiguous_address")
        labels = host.split(".")
        if (":" in host or len(host) > 253
            or any(len(label) > 63 or label.startswith("-") or label.endswith("-") for label in labels)
            or not re.fullmatch(r"[a-z0-9_-]+(?:\.[a-z0-9_-]+)*", host)):
            _reject("invalid_host")
    else:
        _public_ip(host)


def _validate_url(value: str) -> URL:
    if not isinstance(value, str) or len(value) > 8192 or re.search(r"[\x00-\x20\x7f\\]", value):
        _reject("invalid_url")
    try:
        url = URL(value)
        if url.scheme not in {"http", "https"} or not url.raw_host:
            _reject("http_only")
        # yarl erases empty userinfo in https://@host; inspect the raw authority.
        if "@" in urlsplit(value).netloc or url.raw_user is not None or url.raw_password is not None:
            _reject("url_credentials")
        if url.port not in {80, 443}:
            _reject("port_not_allowed")
        host = url.raw_host.lower().rstrip(".")
        _check_host(host)
        for key, _ in parse_qsl(url.query_string, keep_blank_values=True, max_num_fields=256):
            if _SECRET_KEY.search(unquote(key)):
                _reject("secret_query")
        path = unquote(unquote(url.path)).lower()
        if host in {"t.me", "telegram.me", "telegram.dog", "www.t.me", "www.telegram.me", "www.telegram.dog"}:
            if re.match(r"^/(?:s/)?(?:\+|joinchat(?:/|$)|addlist(?:/|$)|c(?:/|$))", path):
                _reject("private_telegram_link")
        # Fragments never reach HTTP and may carry access tokens.
        return url.with_host(host).with_fragment(None)
    except (ValueError, UnicodeError, OverflowError):
        _reject("invalid_url")


def _redacted_url(value) -> str:
    """On failures retain at most a validated public origin, never a path/query."""
    try:
        url = URL(value)
        _check_host(url.raw_host or "")
        if url.scheme in {"http", "https"} and url.port in {80, 443}:
            return str(url.origin()) + "/"
    except (ValueError, TypeError, _Failure):
        pass
    return "[redacted]"


class _PublicResolver(AbstractResolver):
    """Validate the exact addresses handed to the connector, not a preflight.

    Every answer must be public; mixed public/private answers fail closed. The
    connector receives only numeric, vetted addresses and never resolves twice.
    """

    def __init__(self):
        self._delegate = aiohttp.ThreadedResolver()

    async def resolve(self, host, port=0, family=socket.AF_UNSPEC):
        _check_host(host)
        if port not in {80, 443}:
            _reject("port_not_allowed")
        try:
            literal = ipaddress.ip_address(host)
        except ValueError:
            answers = await self._delegate.resolve(host, port, family=family)
        else:
            answers = [{"host": str(literal)}]
        if not answers:
            raise OSError("empty DNS answer")
        checked = []
        for answer in answers:
            address = _public_ip(answer["host"])
            checked.append({
                "hostname": host, "host": str(address), "port": port,
                "family": socket.AF_INET6 if address.version == 6 else socket.AF_INET,
                "proto": socket.IPPROTO_TCP,
                "flags": socket.AI_NUMERICHOST | socket.AI_NUMERICSERV,
            })
        return checked

    async def close(self):
        await self._delegate.close()


class _PublicConnector(aiohttp.TCPConnector):
    async def _resolve_host(self, host, port, traces=None):
        # aiohttp 3.14's default implementation bypasses AbstractResolver for
        # literal IPs. Route those through the same policy on every connection.
        return await self._resolver.resolve(host, port, family=self._family)


@dataclass
class _Budget:
    remaining: int
    redirects: int = 0


async def _read_decoded(response, budget: _Budget):
    encoding = response.headers.get("Content-Encoding", "identity").strip().lower()
    if encoding not in {"", "identity", "gzip", "deflate"}:
        raise _Failure("unsupported", "content_encoding")
    decoder = None
    pending = b""
    if encoding == "gzip":
        decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    elif encoding == "deflate":
        # HTTP deflate is zlib-wrapped, but raw deflate is also common.
        pending = await response.content.read(2)
        while len(pending) < 2:
            more = await response.content.read(2 - len(pending))
            if not more:
                break
            pending += more
        wrapped = len(pending) == 2 and pending[0] & 15 == 8 and int.from_bytes(pending, "big") % 31 == 0
        decoder = zlib.decompressobj(zlib.MAX_WBITS if wrapped else -zlib.MAX_WBITS)
    retained = bytearray()
    while True:
        chunk = pending or await response.content.read(min(16_384, budget.remaining + 1))
        pending = b""
        if not chunk:
            if decoder is not None and not decoder.eof:
                raise _Failure("transient_error", "incomplete_compression")
            return bytes(retained), False
        if decoder is None:
            decoded = chunk
        else:
            # At most one sentinel byte beyond the remaining budget is ever
            # decoded; no unbounded gzip allocation inside aiohttp or zlib.
            decoded = decoder.decompress(chunk, budget.remaining + 1)
        take = min(len(decoded), budget.remaining)
        retained.extend(decoded[:take])
        budget.remaining -= take
        if len(decoded) > take:
            response.close()
            return bytes(retained), True
        if decoder is not None:
            if decoder.eof and decoder.unused_data:
                if encoding != "gzip":
                    raise _Failure("transient_error", "invalid_compression")
                pending = decoder.unused_data
                decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
            else:
                pending = decoder.unconsumed_tail
            # Handle concatenated gzip members arriving in separate chunks.
            if decoder.eof and not pending:
                pending = await response.content.read(16_384)
                if pending:
                    if encoding != "gzip":
                        raise _Failure("transient_error", "invalid_compression")
                    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)


_DROP_TAGS = {"script", "style", "header", "nav", "footer", "template", "noscript", "svg", "canvas", "iframe", "object", "embed", "form"}
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_BLOCKS = {"p", "div", "article", "section", "main", "li", "ul", "ol", "pre", "blockquote", "br", "hr", "h1", "h2", "h3", "h4", "tr", "td"}


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.parts = []
        self.readme = []
        self.titles = []
        self.description = ""
        self.password = False
        self.challenge = False
        self.noscript = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and (attrs.get("type") or "").lower() == "password":
            self.password = True
        markers = " ".join(attrs.get(key) or "" for key in ("id", "class", "src"))
        if re.search(r"cf-chl-|challenge-platform|g-recaptcha|h-captcha|cf-turnstile", markers, re.I):
            self.challenge = True
        parent = self.stack[-1] if self.stack else ("", False, False, False, False)
        blocked = parent[1] or tag in _DROP_TAGS or "hidden" in attrs or (attrs.get("aria-hidden") or "").lower() == "true"
        blocked = blocked or (attrs.get("role") or "").lower() in {"navigation", "banner", "contentinfo"}
        blocked = blocked or bool(re.search(r"display\s*:\s*none|visibility\s*:\s*hidden", attrs.get("style") or "", re.I))
        head = parent[2] or tag == "head"
        title = parent[3] or tag == "title"
        readme = parent[4] or attrs.get("id") in {"readme", "readme-ov-file", "readme-container"} or "markdown-body" in (attrs.get("class") or "").split()
        if tag == "meta" and not blocked:
            name = (attrs.get("name") or attrs.get("property") or "").lower()
            if name == "description" or (name == "og:description" and not self.description):
                self.description = attrs.get("content") or ""
        if tag in _BLOCKS and not blocked:
            self.parts.append("\n")
            if readme:
                self.readme.append("\n")
        if tag not in _VOID:
            if len(self.stack) >= 256:
                raise _Failure("unsupported", "html_too_complex")
            self.stack.append((tag, blocked, head, title, readme))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                if tag in _BLOCKS and not self.stack[index][1]:
                    self.parts.append("\n")
                    if self.stack[index][4]:
                        self.readme.append("\n")
                del self.stack[index:]
                break

    def handle_data(self, data):
        current = self.stack[-1] if self.stack else ("", False, False, False, False)
        if any(item[0] == "noscript" for item in self.stack):
            self.noscript.append(data)
        if current[1]:
            return
        if current[3]:
            self.titles.append(data)
        elif not current[2]:
            self.parts.append(data)
            if current[4]:
                self.readme.append(data)


def _plain(value: str) -> str:
    return " ".join("".join(c for c in value if c.isprintable() or c.isspace()).split())


def _repo_path(url: URL):
    if url.host not in {"github.com", "www.github.com"}:
        return None
    match = re.fullmatch(r"/([A-Za-z0-9_-]+)/([A-Za-z0-9_.-]+)/?", url.path)
    if not match or match[2] in {".", ".."}:
        return None
    return match[1], match[2].removesuffix(".git")


def _document(result: dict, payload: bytes, truncated: bool, mime: str, charset: str, url: URL):
    if payload.startswith((b"%PDF-", b"PK\x03\x04", b"\x1f\x8b", b"7z\xbc\xaf\x27\x1c", b"Rar!")):
        raise _Failure("unsupported", "binary_content")
    try:
        source = payload.decode(charset, errors="replace")
    except (LookupError, ValueError):
        source = payload.decode("utf-8", errors="replace")
    if source and sum(c == "\ufffd" or (not c.isprintable() and not c.isspace()) for c in source) > max(3, len(source) // 100):
        raise _Failure("unsupported", "binary_content")
    title = description = ""
    parser = None
    if mime in {"text/html", "application/xhtml+xml"}:
        parser = _HTMLText()
        parser.feed(source)
        parser.close()
        title = _plain("".join(parser.titles))[:512]
        description = _plain(parser.description)[:1600]
        content = "".join(parser.readme if _repo_path(url) else parser.parts)
    else:
        content = source
    content = _plain(content)
    result.update(title=title, description=description, text=content[:_MAX_TEXT],
                  content_sha256=hashlib.sha256(payload).hexdigest(),
                  content_truncated=truncated or len(content) > _MAX_TEXT)
    # A long title/meta description or navigation never qualifies as body text.
    meaningful = sum(c.isalnum() for c in result["text"])
    visible = _plain("".join(parser.parts)) if parser else content
    challenge_title = re.search(r"^(?:just a moment|security check|robot check|captcha|(?:403\s+)?forbidden)\b", title, re.I)
    shell_intro = re.match(r"^(?:(?:you (?:need|must)|please)\s+)?(?:enable|requires?|need|javascript)\b", visible, re.I)
    if (parser and parser.challenge) or challenge_title or _CHALLENGE.search(title + " " + visible[:4000]):
        result.update(status="access_limited", reason="challenge_or_robots")
    elif (parser and parser.password) or _LOGIN.search(title) or _LOGIN.search(visible[:1000]):
        result.update(status="access_limited", reason="login_required")
    elif url.path.rstrip("/").lower().endswith("/robots.txt"):
        result.update(status="unsupported", reason="robots_policy")
    elif _JS_SHELL.search(title) or (shell_intro and _JS_SHELL.search(visible[:300])):
        result.update(status="unsupported", reason="javascript_shell")
    elif parser and _repo_path(url) and not parser.readme:
        result.update(status="unsupported", reason="readme_not_available")
    elif meaningful < 250:
        shell = _JS_SHELL.search(content) or (parser and _JS_SHELL.search(" ".join(parser.noscript)))
        result.update(status="unsupported", reason="javascript_shell" if shell else "insufficient_text")
    else:
        result.update(status="readable", reason="content_extracted")


async def _fetch(session, url: URL, budget: _Budget, result: dict, *, api=False):
    seen = set()
    while True:
        url = _validate_url(str(url))
        result["final_url"] = str(url)
        if _DOWNLOAD.search(unquote(url.path)):
            raise _Failure("unsupported", "download_not_supported")
        if str(url) in seen:
            raise _Failure("transient_error", "redirect_loop")
        seen.add(str(url))
        async with session.get(url, allow_redirects=False, proxy=None, headers={
            "Accept": "application/vnd.github+json" if api else "text/html, application/xhtml+xml, text/plain;q=0.9, text/*;q=0.5",
        }) as response:
            # No implicit redirects: this is also an independent final-host check.
            final = _validate_url(str(response.url))
            result.update(final_url=str(final), http_status=response.status)
            code = response.status
            if code in _REDIRECTS:
                location = response.headers.get("Location")
                if not location:
                    raise _Failure("transient_error", "redirect_without_location")
                if budget.redirects >= 5:
                    raise _Failure("transient_error", "too_many_redirects")
                # Validate raw Location *before* yarl can normalize credentials,
                # control characters, local destinations or secret parameters.
                if re.search(r"[\x00-\x20\x7f\\]", location):
                    _reject("invalid_redirect")
                try:
                    if "@" in urlsplit(location).netloc:
                        _reject("url_credentials")
                    url = _validate_url(str(final.join(URL(location))))
                except (ValueError, UnicodeError):
                    _reject("invalid_redirect")
                budget.redirects += 1
                continue
            if code in {404, 410}:
                raise _Failure("gone", "http_not_found")
            if code in {401, 403}:
                raise _Failure("access_limited", "http_access_denied")
            if code in {408, 425, 429} or 500 <= code <= 599:
                raise _Failure("transient_error", "http_retryable")
            if not 200 <= code <= 299:
                raise _Failure("unsupported", "http_status")
            if code == 206 or response.headers.get("Content-Range"):
                raise _Failure("transient_error", "partial_response")
            mime = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            text_mime = mime.startswith("text/") or mime == "application/xhtml+xml"
            if not ((api and mime in {"application/json", "application/vnd.github+json"}) or (not api and text_mime)):
                raise _Failure("unsupported", "content_type")
            if _DOWNLOAD.search(unquote(response.headers.get("Content-Disposition", ""))):
                raise _Failure("unsupported", "download_not_supported")
            payload, truncated = await _read_decoded(response, budget)
            return payload, truncated, mime, response.charset or "utf-8", final


async def _archived(session, url: URL, budget: _Budget, result: dict, timeout: float):
    repo = _repo_path(url)
    if not repo or budget.remaining < 512:
        return
    try:
        # Optional metadata shares both the overall deadline and byte/redirect
        # budgets. A missing README/API error can never erase the repo result.
        async with asyncio.timeout(min(2, timeout / 4)):
            api_url = _validate_url(f"https://api.github.com/repos/{repo[0]}/{repo[1]}")
            payload, truncated, _, _, final = await _fetch(session, api_url, budget, {}, api=True)
            if final.host != "api.github.com" or truncated:
                return
            data = json.loads(payload)
            if isinstance(data, dict) and type(data.get("archived")) is bool:
                result["repo_archived"] = data["archived"]
    except (_Failure, aiohttp.ClientError, OSError, TimeoutError, ValueError, RecursionError, zlib.error):
        pass


async def _github_readme(session, target, budget, result):
    owner,repo=_repo_path(target)
    metadata_url=_validate_url(f'https://api.github.com/repos/{owner}/{repo}')
    payload,truncated,_,_,_=await _fetch(session,metadata_url,budget,result,api=True)
    if truncated:raise _Failure('unsupported','metadata_too_large')
    try:metadata=json.loads(payload)
    except (ValueError,RecursionError):raise _Failure('transient_error','invalid_repository_metadata') from None
    if not isinstance(metadata,dict):raise _Failure('transient_error','invalid_repository_metadata')
    if metadata.get('private'):raise _Failure('rejected','private_repository')
    if type(metadata.get('archived')) is bool:result['repo_archived']=metadata['archived']
    readme_url=_validate_url(f'https://api.github.com/repos/{owner}/{repo}/readme')
    try:payload,truncated,_,_,_=await _fetch(session,readme_url,budget,result,api=True)
    except _Failure as failure:
        if failure.status=='gone':raise _Failure('unsupported','readme_not_available') from None
        raise
    if truncated:raise _Failure('unsupported','readme_response_too_large')
    try:document=json.loads(payload)
    except (ValueError,RecursionError):raise _Failure('transient_error','invalid_readme_metadata') from None
    if not isinstance(document,dict):raise _Failure('transient_error','invalid_readme_metadata')
    if document.get('encoding')!='base64' or not isinstance(document.get('content'),str):raise _Failure('unsupported','readme_not_available')
    try:body=base64.b64decode(''.join(document['content'].split()),validate=True)
    except ValueError:raise _Failure('unsupported','readme_not_available') from None
    _document(result,body,False,'text/plain','utf8',target)
    result.update(title=_plain(metadata.get('full_name') or repo),description=_plain(metadata.get('description') or ''),final_url=str(readme_url),source_method='github_readme_api')


async def review_url(url, timeout=15, max_bytes=800000) -> dict:
    """Review one URL without side effects beyond public, unauthenticated GETs.

    Python 3.11+, aiohttp 3.14.5. ``timeout`` is an overall deadline, including
    DNS, redirects, reading and optional GitHub metadata. ``max_bytes`` bounds
    retained decoded bytes across all responses, with one detection byte. Text
    is capped at 16,000 characters. ``reason`` is a stable, non-secret code.
    Unsafe inputs/DNS return ``rejected`` with origin-only redacted metadata;
    ordinary DNS/network failures return ``transient_error`` without exceptions
    or server error details. Caller cancellation still propagates.
    """
    result = {
        "requested_url": _redacted_url(url), "final_url": None,
        "title": "", "description": "", "text": "", "http_status": None,
        "status": "transient_error", "reason": "network_error",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "content_sha256": None, "content_truncated": False,
    }
    complete = False
    try:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            _reject("invalid_timeout")
        try:
            timeout = float(timeout)
        except OverflowError:
            _reject("invalid_timeout")
        if not math.isfinite(timeout) or timeout <= 0:
            _reject("invalid_timeout")
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
            _reject("invalid_max_bytes")
        target = _validate_url(url)
        result["requested_url"] = str(target)
        budget = _Budget(max_bytes)
        deadline = monotonic() + timeout
        async with asyncio.timeout(timeout):
            resolver = _PublicResolver()
            try:
                connector = _PublicConnector(resolver=resolver, use_dns_cache=False,
                                             force_close=True, family=socket.AF_UNSPEC, limit=1)
                async with aiohttp.ClientSession(
                    connector=connector, trust_env=False, cookie_jar=aiohttp.DummyCookieJar(),
                    auto_decompress=False, timeout=aiohttp.ClientTimeout(total=timeout),
                    read_bufsize=16_384, headers={"Accept-Encoding": "gzip, deflate", "User-Agent": "Bookmarkcore-LinkReview/1.0"},
                ) as session:
                    api_fallback=False
                    if _repo_path(target):
                        try:
                            async with asyncio.timeout(min(4,timeout/3)):
                                payload,truncated,mime,charset,final=await _fetch(session,target,budget,result)
                                _document(result,payload,truncated,mime,charset,final)
                            api_fallback=result['status'] in {'unsupported','access_limited'}
                        except (aiohttp.ClientError,OSError,TimeoutError):api_fallback=True
                        except _Failure as failure:
                            if failure.status in {'gone','access_limited','transient_error'}:api_fallback=True
                            else:raise
                    else:
                        payload,truncated,mime,charset,final=await _fetch(session,target,budget,result)
                        _document(result,payload,truncated,mime,charset,final)
                    if api_fallback:
                        await _github_readme(session,target,budget,result)
                        final=target
                    # asyncio cancellation runs only when control is yielded;
                    # include synchronous parsing/normalization in the deadline.
                    if monotonic() >= deadline:
                        raise TimeoutError
                    complete = True
                    if not api_fallback:
                        await _archived(session, final, budget, result, timeout)
            finally:
                await resolver.close()
    except _Failure as error:
        result.update(status=error.status, reason=error.reason)
        if error.status == "rejected":
            result.update(requested_url=_redacted_url(url), final_url=_redacted_url(result["final_url"]))
    except TimeoutError:
        if not complete:
            result.update(status="transient_error", reason="timeout")
    except (aiohttp.ClientError, OSError, zlib.error):
        if not complete:
            result.update(status="transient_error", reason="network_error")
        result.update(requested_url=_redacted_url(url), final_url=_redacted_url(result["final_url"]))
    return result

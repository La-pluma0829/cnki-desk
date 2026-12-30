import hashlib
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, urlsplit

LOGIN = "需要重新登录"
CAPTCHA = "等待人工验证"
DENIED = "当前文献无下载权限"
SAVED = "已保存到本地"
CLOUD = "已交给外部同步目录"
WAITING = "排队中"


class DeskError(Exception):
    """Message safe to show to the reader."""


class Blocked(DeskError):
    """The browser must wait for a person."""


@dataclass
class Results:
    total: int
    rows: list[dict]
    number: int


def cnki_url(url):
    try:
        parts = urlsplit(url)
        return (
            parts.scheme in ("https", "http")
            and re.fullmatch(r"(?:[a-z0-9-]+\.)*cnki\.net", parts.hostname or "")
            and not parts.username
            and not parts.password
            and parts.port in (None, 80, 443)
            and not re.search(r"[\\\s\x00-\x1f]", url)
        )
    except ValueError:
        return False


def identity(url):
    parts = urlsplit(url)
    params = {k.lower(): v for k, v in parse_qsl(parts.query)}
    if "filename" in params:
        return (params.get("dbcode", "") + ":" + params["filename"]).upper()
    return hashlib.sha256(parts._replace(fragment="").geturl().encode()).hexdigest()


def row_marker(row):
    # Signed detail URLs can change even when a page has not moved.
    return "|".join(str(row.get(k) or "").strip() for k in ("title", "authors", "journal", "year"))


def check_access(url, title, body, challenge=False, login=False):
    address = urlsplit(url)
    route = ((address.hostname or "") + address.path).lower()
    if (
        challenge
        or re.search("verify|captcha", route)
        or re.search(
            "安全验证|人机验证|请完成验证|请进行验证|访问验证|访问过于频繁|拖动滑块|异常访问|验证码校验",
            title + body,
        )
    ):
        raise Blocked(CAPTCHA)
    if (
        login
        or re.search(r"(^login\.|/login\b|/signin\b)", route)
        or re.search("登录知网|用户登录|统一身份认证", title)
        or re.search("请先登录|登录已过期|登录超时|请重新登录|登录后下载", body)
    ):
        raise Blocked(LOGIN)
    if re.search(
        "无下载权限|没有下载权限|没有权限下载|未购买该资源|无权下载|未订购|权限不足|无权访问|不在.*?订购范围|付费下载|购买全文",
        body,
    ):
        raise DeskError(DENIED)

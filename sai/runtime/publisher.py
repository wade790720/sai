"""The publisher a link belongs to, so Research counts two links from one publisher as one group."""

from __future__ import annotations

from urllib.parse import urlsplit

_TWO_LABEL_SUFFIXES = frozenset(
    {
        "co.uk",
        "ac.uk",
        "gov.uk",
        "org.uk",
        "com.tw",
        "org.tw",
        "gov.tw",
        "edu.tw",
        "net.tw",
        "idv.tw",
        "com.au",
        "net.au",
        "org.au",
        "co.jp",
        "ne.jp",
        "or.jp",
        "com.cn",
        "com.hk",
        "co.kr",
        "com.sg",
    }
)


def publisher_domain(url_or_host: str) -> str:
    host = ((urlsplit(url_or_host).hostname or "") if "://" in (url_or_host or "") else url_or_host or "").lower()
    labels = [x for x in host.split(".") if x]
    if len(labels) >= 3 and ".".join(labels[-2:]) in _TWO_LABEL_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:]) if len(labels) >= 2 else host

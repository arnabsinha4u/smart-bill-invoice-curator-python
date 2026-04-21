from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urljoin

from app.config import get_settings

SITE_NAME = "Smart Bill Invoice Curator"
SITE_DESCRIPTION = (
    "Secure invoice intake, human-reviewed extraction, and archive-ready billing workflows "
    "for finance teams that need calm operations and clean records."
)


@dataclass(frozen=True)
class PageMeta:
    title: str
    description: str
    path: str
    article: bool = False
    noindex: bool = False
    published_time: str | None = None
    modified_time: str | None = None

    @property
    def canonical_url(self) -> str:
        return absolute_url(self.path)

    @property
    def og_type(self) -> str:
        return "article" if self.article else "website"


def get_site_url() -> str:
    return get_settings().site_url.rstrip("/")


def absolute_url(path: str = "/") -> str:
    return urljoin(f"{get_site_url()}/", path.lstrip("/"))


def build_page_meta(
    title: str,
    description: str,
    path: str,
    *,
    article: bool = False,
    noindex: bool = False,
    published_time: str | None = None,
    modified_time: str | None = None,
) -> PageMeta:
    return PageMeta(
        title=title,
        description=description,
        path=path,
        article=article,
        noindex=noindex,
        published_time=published_time,
        modified_time=modified_time,
    )


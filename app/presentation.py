from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, TypedDict

from fastapi import Request
from fastapi.responses import Response
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.http import no_store_headers
from app.schemas import DataSource, SessionStatus
from app.site import SITE_DESCRIPTION, SITE_NAME, PageMeta, absolute_url
from app.workspace import attach_workspace_cookie


@dataclass(frozen=True)
class NavigationItem:
    href: str
    label: str
    description: str
    icon: str


class RouteLabelEntry(TypedDict, total=False):
    prefix: str
    exact: bool
    eyebrow: str
    title: str
    body: str


NAVIGATION_ITEMS = [
    NavigationItem("/dashboard", "Dashboard", "Monthly pulse", "home"),
    NavigationItem("/bills", "Bills", "Active working set", "receipt"),
    NavigationItem("/scan", "Scan", "Camera and upload", "camera"),
    NavigationItem("/review", "Review", "Verify extraction", "check-sheet"),
    NavigationItem("/archive", "Archive", "Past records", "archive"),
]

UTILITY_LINKS = [
    {"href": "/about", "label": "About"},
    {"href": "/contact", "label": "Contact"},
    {"href": "/privacy", "label": "Privacy"},
    {"href": "/login", "label": "Secure Access"},
]

ROUTE_LABELS: list[RouteLabelEntry] = [
    {
        "prefix": "/",
        "exact": True,
        "eyebrow": "Public site",
        "title": "System design, trust, and workflow overview",
        "body": "A search-friendly front door for the product while the actual working routes stay private.",
    },
    {
        "prefix": "/dashboard",
        "eyebrow": "Workspace",
        "title": "Invoice command view",
        "body": "Totals, recent activity, and backlog signals stay legible across desktop and mobile.",
    },
    {
        "prefix": "/scan",
        "eyebrow": "Intake",
        "title": "Capture and upload",
        "body": "Use the camera on mobile or drop a document from desktop without breaking the validation flow.",
    },
    {
        "prefix": "/review",
        "eyebrow": "Verification",
        "title": "Human review before persistence",
        "body": "The extracted fields stay editable so operators can correct edge cases before save.",
    },
    {
        "prefix": "/bills",
        "eyebrow": "Operations",
        "title": "Open invoice working set",
        "body": "Search, filter, and inspect active invoices without exposing browser roles to the database.",
    },
    {
        "prefix": "/archive",
        "eyebrow": "History",
        "title": "Archived ledger reference",
        "body": "Processed records stay available as a read-focused reference surface.",
    },
    {
        "prefix": "/about",
        "eyebrow": "Trust",
        "title": "Architecture and operating model",
        "body": "The product story, technical boundaries, and design decisions in one place.",
    },
    {
        "prefix": "/contact",
        "eyebrow": "Support",
        "title": "Operational contact surface",
        "body": "Clear public contact points for support and security reporting.",
    },
    {
        "prefix": "/privacy",
        "eyebrow": "Governance",
        "title": "Data handling and retention",
        "body": "An indexable description of how the private workflow handles documents and records.",
    },
    {
        "prefix": "/login",
        "eyebrow": "Access",
        "title": "Secure workspace session",
        "body": "A small-footprint access layer for protected database and extraction surfaces.",
    },
]


def get_route_label(path: str) -> dict[str, str]:
    for item in ROUTE_LABELS:
        exact = bool(item.get("exact", False))
        prefix = item["prefix"]
        if (exact and path == prefix) or (not exact and path.startswith(prefix)):
            return {"eyebrow": item["eyebrow"], "title": item["title"], "body": item["body"]}
    default = ROUTE_LABELS[0]
    return {"eyebrow": default["eyebrow"], "title": default["title"], "body": default["body"]}


def build_base_context(
    request: Request,
    *,
    meta: PageMeta,
    session_status: SessionStatus,
    source: DataSource = "mock",
    workspace_cookie_value: str | None = None,
) -> dict[str, Any]:
    route_label = get_route_label(request.url.path)
    data_status = "Private schema live" if source == "database" else "Demo dataset"
    if (session_status.protection.database or session_status.protection.extraction) and (
        not session_status.configured or not session_status.authenticated
    ):
        access_status = "Secure actions locked"
    elif session_status.authenticated:
        principal = session_status.displayName or session_status.email or session_status.username
        access_status = f"Signed in as {principal}" if principal else "Signed in"
    elif session_status.configured:
        access_status = "Access available"
    else:
        access_status = "Open workspace"

    return {
        "request": request,
        "page_meta": meta,
        "session": session_status,
        "source": source,
        "site_name": SITE_NAME,
        "site_description": SITE_DESCRIPTION,
        "site_url": get_settings().site_url.rstrip("/"),
        "opengraph_image_url": absolute_url("/opengraph-image"),
        "twitter_image_url": absolute_url("/twitter-image"),
        "route_label": route_label,
        "navigation_items": NAVIGATION_ITEMS,
        "utility_links": UTILITY_LINKS,
        "data_status": data_status,
        "access_status": access_status,
        "workspace_locked": (session_status.protection.database or session_status.protection.extraction)
        and (not session_status.configured or not session_status.authenticated),
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
        "workspace_cookie_value": workspace_cookie_value,
        "json_dumps": json.dumps,
    }


def render_template(
    templates: Jinja2Templates,
    request: Request,
    template_name: str,
    context: dict[str, Any],
    *,
    status_code: int = 200,
    workspace_cookie_value: str | None = None,
    no_store: bool = False,
    noindex_header: bool = False,
    cache_control: str | None = None,
) -> Response:
    headers: dict[str, str] | None = no_store_headers() if no_store else None
    if headers is None and cache_control is not None:
        headers = {"Cache-Control": cache_control}
    response = templates.TemplateResponse(
        request=request,
        name=template_name,
        context=context,
        status_code=status_code,
        headers=headers,
    )
    if noindex_header:
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    attach_workspace_cookie(response, workspace_cookie_value)
    return response

from __future__ import annotations

import base64
import csv
import json
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from io import StringIO
from pathlib import Path
from typing import Any, cast
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.db_bootstrap import initialize_database
from app.extraction import extract_invoice_draft
from app.formatting import format_compact_number, format_currency, format_quantity, format_short_date, today_utc
from app.http import (
    HttpError,
    assert_same_origin,
    enforce_rate_limit,
    get_client_address,
    handle_route_error,
    json_no_store,
    read_json_body,
)
from app.line_items import get_unit_gross_amount, normalize_draft_extraction, normalize_invoice_record
from app.presentation import build_base_context, render_template
from app.repositories import DatabaseInvoiceRepository, DemoInvoiceRepository
from app.schemas import DataSource, DraftExtraction, InvoiceApiPayload, InvoiceRecord, SessionStatus
from app.security import (
    build_auth0_logout_url,
    clear_auth0_identity,
    create_auth0_client,
    create_session_token,
    get_auth_mode,
    get_workspace_protection,
    is_auth0_configured,
    is_legacy_auth_configured,
    session_status_from_request,
    store_auth0_identity,
    verify_password,
)
from app.site import SITE_NAME, PageMeta, build_page_meta
from app.validation import draft_from_form, validate_extract_payload, validate_invoice_payload
from app.workspace import (
    WorkspaceState,
    attach_workspace_cookie,
    clear_workspace_draft,
    get_review_draft,
    get_workspace_state,
    list_demo_invoices,
    resolve_preview,
    save_demo_invoices,
    set_workspace_draft,
    store_preview,
)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FILE_FIELD = File(...)
PUBLIC_CACHE_CONTROL = "public, max-age=600, stale-while-revalidate=60"

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
templates.env.globals.update(
    format_compact_number=format_compact_number,
    format_currency=format_currency,
    format_quantity=format_quantity,
    format_short_date=format_short_date,
    get_unit_gross_amount=get_unit_gross_amount,
)
templates.env.filters["urlencode"] = lambda value: quote(str(value), safe="")


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        nonce = secrets.token_urlsafe(16)
        request.state.csp_nonce = nonce
        response: Response = await call_next(request)
        settings = get_settings()
        content_security_policy = [
            "default-src 'self'",
            f"script-src 'self' https://cdn.jsdelivr.net 'nonce-{nonce}'",
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data: blob:",
            "font-src 'self' data:",
            "media-src 'self' blob: data:",
            "worker-src 'self' blob:",
            "connect-src 'self' https://api.groq.com",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
            "manifest-src 'self'",
        ]
        if settings.is_production:
            content_security_policy.append("upgrade-insecure-requests")
        response.headers.setdefault("Content-Security-Policy", "; ".join(content_security_policy))
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(self), microphone=(), geolocation=(), browsing-topics=()"
        )
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        if settings.is_production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains; preload")
        return response


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    initialize_database()
    yield


app = FastAPI(title=SITE_NAME, lifespan=lifespan)
app.add_middleware(
    SessionMiddleware,
    secret_key=get_settings().session_secret,
    session_cookie=get_settings().session_state_cookie_name,
    same_site="lax",
    https_only=get_settings().is_production,
    max_age=get_settings().session_duration_seconds,
)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.add_middleware(SecurityHeadersMiddleware)
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def htmx_request(request: Request) -> bool:
    return request.headers.get("HX-Request", "").lower() == "true"


InvoiceRepositorySelection = tuple[
    str,
    WorkspaceState,
    str | None,
    DataSource,
    DatabaseInvoiceRepository | DemoInvoiceRepository,
]


def invoice_repository_for_request(request: Request, session_status: SessionStatus) -> InvoiceRepositorySelection:
    workspace_id, workspace, workspace_cookie_value = get_workspace_state(request)
    if session_status.protection.database and session_status.authenticated and session_status.configured:
        return workspace_id, workspace, workspace_cookie_value, "database", DatabaseInvoiceRepository()
    return (
        workspace_id,
        workspace,
        workspace_cookie_value,
        "mock",
        DemoInvoiceRepository(loader=lambda: list_demo_invoices(workspace), saver=lambda items: save_demo_invoices(workspace, items)),
    )


def require_database_session(request: Request) -> None:
    session_status = session_status_from_request(request)
    if not session_status.protection.database:
        return
    if not session_status.configured:
        raise HttpError(503, "Database access is protected but active authentication is not configured.", "auth_not_configured")
    if not session_status.authenticated:
        raise HttpError(401, "Sign in to access the secure workspace.", "auth_required")


def require_extraction_session(request: Request) -> None:
    session_status = session_status_from_request(request)
    if not session_status.protection.extraction:
        return
    if not session_status.configured:
        raise HttpError(503, "Live extraction is protected but active authentication is not configured.", "auth_not_configured")
    if not session_status.authenticated:
        raise HttpError(401, "Sign in to use live extraction.", "auth_required")


def operational_meta(title: str, description: str, path: str) -> PageMeta:
    return build_page_meta(title, description, path, noindex=True)


def article_meta(title: str, description: str, path: str) -> PageMeta:
    published = "2026-04-20T00:00:00Z"
    return build_page_meta(title, description, path, article=True, published_time=published, modified_time=published)


@app.exception_handler(HttpError)
async def http_error_handler(_: Request, exc: HttpError) -> Response:
    return handle_route_error(exc)


@app.get("/icon.svg")
async def icon_file() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "icon.svg", media_type="image/svg+xml")


@app.get("/manifest.webmanifest")
async def manifest() -> Response:
    payload = {
        "name": "Smart Bill Invoice Curator",
        "short_name": "Bill Curator",
        "description": "Secure invoice intake, review, and archive workflows for finance operations teams.",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#dbe4f4",
        "theme_color": "#d6e0f3",
        "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml"}],
    }
    response = Response(content=json.dumps(payload), media_type="application/manifest+json")
    response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return response


@app.get("/robots.txt")
async def robots() -> PlainTextResponse:
    site_url = get_settings().site_url.rstrip("/")
    content = "\n".join(
        [
            "User-agent: *",
            "Allow: /",
            "Allow: /about",
            "Allow: /contact",
            "Allow: /privacy",
            "Allow: /login",
            "Disallow: /api/",
            "Disallow: /dashboard",
            "Disallow: /bills",
            "Disallow: /review",
            "Disallow: /scan",
            "Disallow: /archive",
            f"Sitemap: {site_url}/sitemap.xml",
        ]
    )
    response = PlainTextResponse(content)
    response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return response


@app.get("/sitemap.xml")
async def sitemap() -> Response:
    now = today_utc().date().isoformat()
    urls = [
        ("/", "weekly", "1.0"),
        ("/about", "monthly", "0.8"),
        ("/contact", "monthly", "0.7"),
        ("/privacy", "monthly", "0.5"),
        ("/login", "monthly", "0.4"),
    ]
    items = "".join(
        f"<url><loc>{get_settings().site_url.rstrip('/')}{path}</loc><lastmod>{now}</lastmod>"
        f"<changefreq>{freq}</changefreq><priority>{priority}</priority></url>"
        for path, freq, priority in urls
    )
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>'
    response = Response(content=xml, media_type="application/xml")
    response.headers["Cache-Control"] = PUBLIC_CACHE_CONTROL
    return response


def social_image_svg(*, title: str, subtitle: str, accent: str, chip_one: str, chip_two: str) -> str:
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="630" viewBox="0 0 1200 630" role="img" aria-labelledby="title desc">
<title id="title">{SITE_NAME}</title>
<desc id="desc">{subtitle}</desc>
<defs>
  <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
    <stop offset="0%" stop-color="#e6edf9" />
    <stop offset="55%" stop-color="#f5f8fd" />
    <stop offset="100%" stop-color="#dbe4f4" />
  </linearGradient>
</defs>
<rect width="1200" height="630" fill="url(#bg)" />
<g transform="translate(72 72)">
  <text x="0" y="28" font-family="Public Sans, Inter, sans-serif" font-size="22" letter-spacing="6" fill="#44556d">SMART BILL INVOICE CURATOR</text>
  <text x="0" y="250" font-family="Public Sans, Inter, sans-serif" font-size="82" font-weight="800" fill="#0f1d33">{title}</text>
  <text x="0" y="328" font-family="Inter, Segoe UI, sans-serif" font-size="30" fill="#44556d">{subtitle}</text>
  <g transform="translate(0 420)">
    <rect width="210" height="48" rx="24" fill="{accent}" />
    <text x="105" y="31" text-anchor="middle" font-family="Inter, Segoe UI, sans-serif" font-size="24" font-weight="700" fill="#f8fffd">{chip_one}</text>
    <rect x="228" width="280" height="48" rx="24" fill="none" stroke="#0f1d33" stroke-width="2" />
    <text x="368" y="31" text-anchor="middle" font-family="Inter, Segoe UI, sans-serif" font-size="24" font-weight="700" fill="#0f1d33">{chip_two}</text>
  </g>
</g>
</svg>"""


@app.get("/opengraph-image")
async def opengraph_image() -> Response:
    return Response(
        social_image_svg(
            title="Secure invoice review with calm operational design.",
            subtitle="Private-schema persistence, human-reviewed extraction, and archive-ready workflows for finance teams.",
            accent="#059669",
            chip_one="Review-first",
            chip_two="Private DB schema",
        ),
        media_type="image/svg+xml",
    )


@app.get("/twitter-image")
async def twitter_image() -> Response:
    return Response(
        social_image_svg(
            title="Secure invoice intake with a private operational core.",
            subtitle="Review-first UI, same-origin API protections, and server-only persistence boundaries.",
            accent="#0ea5e9",
            chip_one="Review first",
            chip_two="Server-only persistence",
        ),
        media_type="image/svg+xml",
    )


@app.get("/workspace/previews/{workspace_id}/{preview_id}")
async def workspace_preview(request: Request, workspace_id: str, preview_id: str) -> Response:
    actual_workspace_id, _, workspace_cookie_value = get_workspace_state(request)
    if actual_workspace_id != workspace_id:
        raise HTTPException(status_code=404)
    asset = resolve_preview(workspace_id, preview_id)
    if asset is None:
        raise HTTPException(status_code=404)
    response = Response(asset.content, media_type=asset.mime_type)
    attach_workspace_cookie(response, workspace_cookie_value)
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


def current_month_invoices(invoices: list[InvoiceRecord]) -> list[InvoiceRecord]:
    prefix = today_utc().strftime("%Y-%m")
    return [invoice for invoice in invoices if invoice.invoiceDate.startswith(prefix)]


def csv_escape_rows(invoices: list[InvoiceRecord]) -> str:
    buffer = StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["vendor", "invoice_number", "invoice_date", "category", "status", "amount_eur"])
    for invoice in invoices:
        writer.writerow(
            [
                invoice.vendorName,
                invoice.invoiceNumber,
                invoice.invoiceDate,
                invoice.category,
                invoice.status,
                f"{invoice.grossAmount:.2f}",
            ]
        )
    return buffer.getvalue()


@app.get("/", response_class=HTMLResponse)
async def home(request: Request) -> Response:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
    meta = build_page_meta(
        "Smart Bill Invoice Curator | Secure invoice workflow",
        "Capture bills, validate AI extraction, and persist approved records into a private Postgres schema with app-level access controls.",
        "/",
    )
    structured_data = {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": SITE_NAME,
        "applicationCategory": "BusinessApplication",
        "operatingSystem": "Web",
        "description": "Secure invoice intake, review, and archive workflows with private-schema Postgres persistence and human validation before save.",
        "url": get_settings().site_url.rstrip("/") + "/",
        "offers": {"@type": "Offer", "price": "0", "priceCurrency": "EUR"},
    }
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    context["structured_data"] = structured_data
    return render_template(
        templates,
        request,
        "pages/home.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        cache_control=PUBLIC_CACHE_CONTROL,
    )


@app.get("/about", response_class=HTMLResponse)
async def about(request: Request) -> Response:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
    meta = article_meta(
        "About | Smart Bill Invoice Curator",
        "Architecture, data boundaries, design rationale, and operating principles behind the Smart Bill Invoice Curator workspace.",
        "/about",
    )
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    return render_template(
        templates,
        request,
        "pages/about.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        cache_control=PUBLIC_CACHE_CONTROL,
    )


@app.get("/contact", response_class=HTMLResponse)
async def contact(request: Request) -> Response:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
    meta = article_meta(
        "Contact | Smart Bill Invoice Curator",
        "Contact information for operations, deployment questions, and security-related inquiries for Smart Bill Invoice Curator deployments.",
        "/contact",
    )
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    return render_template(
        templates,
        request,
        "pages/contact.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        cache_control=PUBLIC_CACHE_CONTROL,
    )


@app.get("/privacy", response_class=HTMLResponse)
async def privacy(request: Request) -> Response:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
    meta = article_meta(
        "Privacy | Smart Bill Invoice Curator",
        "Summary of document handling, session security, retention expectations, and deployment responsibilities for Smart Bill Invoice Curator deployments.",
        "/privacy",
    )
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    return render_template(
        templates,
        request,
        "pages/privacy.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        cache_control=PUBLIC_CACHE_CONTROL,
    )


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request) -> Response:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
    meta = build_page_meta(
        "Login | Smart Bill Invoice Curator",
        "Unlock the protected workspace for live extraction and private-schema invoice storage when secure services are enabled safely.",
        "/login",
    )
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    return render_template(
        templates,
        request,
        "pages/login.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        cache_control=PUBLIC_CACHE_CONTROL,
    )


@app.get("/auth/login")
async def auth0_login(request: Request) -> Response:
    if get_auth_mode() != "auth0":
        return RedirectResponse("/login", status_code=303)
    if not is_auth0_configured():
        raise HttpError(503, "Auth0 mode is enabled, but Auth0 is not configured.", "auth_not_configured")
    client = create_auth0_client()
    response = await client.authorize_redirect(request, get_settings().auth0_callback_url)
    return cast(Response, response)


@app.get("/auth/callback")
async def auth0_callback(request: Request) -> Response:
    if get_auth_mode() != "auth0":
        return RedirectResponse("/login", status_code=303)
    if not is_auth0_configured():
        raise HttpError(503, "Auth0 mode is enabled, but Auth0 is not configured.", "auth_not_configured")
    client = create_auth0_client()
    token = await client.authorize_access_token(request)
    userinfo = token.get("userinfo")
    if not isinstance(userinfo, dict):
        fetched_userinfo = await client.userinfo(token=token)
        userinfo = fetched_userinfo if isinstance(fetched_userinfo, dict) else None
    if not isinstance(userinfo, dict):
        raise HttpError(502, "Auth0 did not return a usable user profile.", "auth_callback_failed")
    store_auth0_identity(request, userinfo)
    return RedirectResponse("/dashboard", status_code=303)


@app.get("/auth/logout")
async def auth0_logout(request: Request) -> Response:
    if get_auth_mode() != "auth0":
        return RedirectResponse("/login", status_code=303)
    clear_auth0_identity(request)
    return RedirectResponse(build_auth0_logout_url(), status_code=303)


def render_access_panel_fragment(request: Request, *, compact: bool, error: str | None = None) -> Response:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
    meta = build_page_meta(SITE_NAME, get_settings().app_description, request.url.path)
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    context["compact"] = compact
    context["error"] = error
    return render_template(
        templates,
        request,
        "components/access_panel.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        no_store=True,
    )


@app.post("/login/panel")
async def login_panel(
    request: Request,
    username: str = Form(""),
    password: str = Form(""),
    compact: bool = Form(False),
) -> Response:
    assert_same_origin(request)
    enforce_rate_limit(key=f"session:post:{get_client_address(request)}", limit=8, window_ms=10 * 60_000)
    if get_auth_mode() != "legacy":
        return render_access_panel_fragment(request, compact=compact, error="Use Auth0 login when Auth0 mode is enabled.")
    settings = get_settings()
    if not is_legacy_auth_configured():
        return render_access_panel_fragment(request, compact=compact, error="Legacy authentication is not configured.")
    if username.strip() != (settings.app_username or "") or not verify_password(password, settings.app_password_hash or ""):
        return render_access_panel_fragment(request, compact=compact, error="Invalid credentials.")
    token = create_session_token(username.strip())
    if token is None:
        return render_access_panel_fragment(request, compact=compact, error="Legacy authentication is not configured.")
    response = Response(status_code=204)
    response.headers["HX-Refresh"] = "true"
    response.set_cookie(
        settings.session_cookie_name,
        token,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
        max_age=settings.session_duration_seconds,
    )
    return response


@app.post("/login/logout")
async def logout_panel(request: Request, compact: bool = Form(False)) -> Response:
    assert_same_origin(request)
    enforce_rate_limit(key=f"session:delete:{get_client_address(request)}", limit=20, window_ms=10 * 60_000)
    if get_auth_mode() != "legacy":
        return RedirectResponse(get_settings().auth0_logout_path, status_code=303)
    response = Response(status_code=204)
    response.headers["HX-Refresh"] = "true"
    response.set_cookie(
        get_settings().session_cookie_name,
        "",
        httponly=True,
        samesite="lax",
        secure=get_settings().is_production,
        path="/",
        expires=0,
    )
    return response


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request) -> Response:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, repository = invoice_repository_for_request(request, session)
    invoices = repository.list_invoices()
    active_invoices = [invoice for invoice in invoices if not invoice.archived]
    archived_invoices = [invoice for invoice in invoices if invoice.archived]
    recent_invoices = sorted(invoices, key=lambda item: item.invoiceDate, reverse=True)[:4]
    month_invoices = current_month_invoices(invoices)
    meta = operational_meta(
        "Dashboard | Smart Bill Invoice Curator",
        "Monthly totals, recent invoice activity, and review-debt signal for the current workspace.",
        "/dashboard",
    )
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    context.update(
        {
            "invoices": invoices,
            "active_invoices": active_invoices,
            "archived_invoices": archived_invoices,
            "recent_invoices": recent_invoices,
            "month_invoices": month_invoices,
            "gross_total": sum(invoice.grossAmount for invoice in month_invoices),
            "net_total": sum(invoice.netAmount for invoice in month_invoices),
            "tax_total": sum(invoice.taxAmount for invoice in month_invoices),
            "pending_count": len([invoice for invoice in active_invoices if invoice.status != "Verified"]),
            "flagged_count": len([invoice for invoice in active_invoices if invoice.flagged]),
        }
    )
    return render_template(
        templates,
        request,
        "pages/dashboard.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        no_store=True,
        noindex_header=True,
    )


@app.get("/scan", response_class=HTMLResponse)
async def scan_page(request: Request) -> Response:
    session = session_status_from_request(request)
    _, workspace, workspace_cookie_value, source, repository = invoice_repository_for_request(request, session)
    invoices = repository.list_invoices()
    recent_scans = sorted(invoices, key=lambda item: item.invoiceDate, reverse=True)[:3]
    meta = operational_meta(
        "Scan | Smart Bill Invoice Curator",
        "Upload or capture invoice documents and move them into extraction review.",
        "/scan",
    )
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    context.update({"recent_scans": recent_scans, "draft": workspace.draft})
    return render_template(
        templates,
        request,
        "pages/scan.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        no_store=True,
        noindex_header=True,
    )


@app.post("/scan/upload")
async def scan_upload(request: Request, document: UploadFile = UPLOAD_FILE_FIELD) -> Response:
    try:
        assert_same_origin(request)
        enforce_rate_limit(key=f"extract:{get_client_address(request)}", limit=8, window_ms=10 * 60_000)
        require_extraction_session(request)
        workspace_id, workspace, workspace_cookie_value = get_workspace_state(request)
        content = await document.read()
        if len(content) > get_settings().uploaded_file_limit_bytes:
            raise HttpError(413, "Request body is too large.", "payload_too_large")
        mime_type = document.content_type or "application/octet-stream"
        if mime_type not in {"image/jpeg", "image/png", "application/pdf"}:
            raise HttpError(400, "mimeType is not supported.", "invalid_payload")
        preview_url = None
        if mime_type.startswith("image/"):
            preview_url = store_preview(workspace_id, workspace, content, mime_type)
        data_url = f"data:{mime_type};base64,{base64.b64encode(content).decode('utf-8')}"
        draft = await extract_invoice_draft(
            file_name=document.filename or "upload",
            mime_type=mime_type,
            data_url=data_url,
            preview_url=preview_url,
        )
        set_workspace_draft(workspace, normalize_draft_extraction(draft))
        response = Response(status_code=204)
        response.headers["HX-Redirect"] = "/review"
        attach_workspace_cookie(response, workspace_cookie_value)
        response.headers.update({"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"})
        return response
    except Exception as error:
        if isinstance(error, HttpError):
            session = session_status_from_request(request)
            _, _, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
            meta = operational_meta("Scan | Smart Bill Invoice Curator", "Scan and upload.", "/scan")
            context = build_base_context(
                request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value
            )
            context["error"] = error.message
            return render_template(
                templates,
                request,
                "fragments/scan_feedback.html",
                context,
                workspace_cookie_value=workspace_cookie_value,
                no_store=True,
            )
        raise


@app.get("/review", response_class=HTMLResponse)
async def review_page(request: Request) -> Response:
    session = session_status_from_request(request)
    _, workspace, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
    draft = normalize_draft_extraction(get_review_draft(workspace))
    meta = operational_meta(
        "Review | Smart Bill Invoice Curator",
        "Inspect and correct extracted invoice data before it reaches the ledger.",
        "/review",
    )
    context = build_base_context(request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value)
    context["draft"] = draft
    return render_template(
        templates,
        request,
        "pages/review.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        no_store=True,
        noindex_header=True,
    )


@app.post("/review/draft")
async def review_draft_update(request: Request) -> Response:
    assert_same_origin(request)
    _, workspace, workspace_cookie_value = get_workspace_state(request)
    form = await request.form()
    lists = {key: form.getlist(key) for key in form.keys()}
    next_draft = draft_from_form(
        {
            "vendor_name": form.get("vendor_name"),
            "invoice_number": form.get("invoice_number"),
            "invoice_date": form.get("invoice_date"),
            "due_date": form.get("due_date"),
            "category": form.get("category"),
            "notes": form.get("notes"),
            "line_item_id": lists.get("line_item_id", []),
            "line_item_description": lists.get("line_item_description", []),
            "line_item_quantity": lists.get("line_item_quantity", []),
            "line_item_unit_net": lists.get("line_item_unit_net", []),
            "line_item_tax": lists.get("line_item_tax", []),
        },
        normalize_draft_extraction(get_review_draft(workspace)),
    )
    set_workspace_draft(workspace, next_draft)
    response = Response(status_code=204)
    attach_workspace_cookie(response, workspace_cookie_value)
    response.headers.update({"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"})
    return response


def draft_to_invoice(draft: DraftExtraction, mode: str) -> InvoiceRecord:
    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    return InvoiceRecord(
        id=draft.id.replace("draft-", "inv-"),
        vendorName=draft.vendorName,
        invoiceNumber=draft.invoiceNumber,
        invoiceDate=draft.invoiceDate,
        dueDate=draft.dueDate,
        category=draft.category,
        status="Verified" if mode == "archive" else "Draft",
        currency="EUR",
        netAmount=draft.totalNet,
        taxAmount=draft.totalTax,
        grossAmount=draft.totalGross,
        confidence=draft.confidence,
        sourceType="scan" if draft.mimeType.startswith("image/") else "upload",
        archived=mode == "archive",
        flagged=len(draft.issues) > 2 or not draft.matched,
        notes=draft.notes,
        previewDataUrl=None,
        lineItems=draft.lineItems,
        createdAt=now,
        updatedAt=now,
    )


@app.post("/review/save")
async def review_save(request: Request, mode: str = Form(...)) -> Response:
    try:
        assert_same_origin(request)
        if mode not in {"draft", "archive"}:
            raise HttpError(400, "Save mode is invalid.", "invalid_payload")
        session = session_status_from_request(request)
        if session.protection.database:
            require_database_session(request)
        _, workspace, workspace_cookie_value, _, repository = invoice_repository_for_request(request, session)
        form = await request.form()
        lists = {key: form.getlist(key) for key in form.keys()}
        current_draft = draft_from_form(
            {
                "vendor_name": form.get("vendor_name"),
                "invoice_number": form.get("invoice_number"),
                "invoice_date": form.get("invoice_date"),
                "due_date": form.get("due_date"),
                "category": form.get("category"),
                "notes": form.get("notes"),
                "line_item_id": lists.get("line_item_id", []),
                "line_item_description": lists.get("line_item_description", []),
                "line_item_quantity": lists.get("line_item_quantity", []),
                "line_item_unit_net": lists.get("line_item_unit_net", []),
                "line_item_tax": lists.get("line_item_tax", []),
            },
            normalize_draft_extraction(get_review_draft(workspace)),
        )
        set_workspace_draft(workspace, current_draft)
        invoice = normalize_invoice_record(draft_to_invoice(current_draft, mode))
        repository.save_invoice(invoice)
        clear_workspace_draft(workspace)
        response = Response(status_code=204)
        response.headers["HX-Redirect"] = "/archive" if mode == "archive" else "/bills"
        attach_workspace_cookie(response, workspace_cookie_value)
        response.headers.update({"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"})
        return response
    except Exception as error:
        if isinstance(error, HttpError):
            session = session_status_from_request(request)
            _, workspace, workspace_cookie_value, source, _ = invoice_repository_for_request(request, session)
            meta = operational_meta("Review | Smart Bill Invoice Curator", "Review draft.", "/review")
            context = build_base_context(
                request, meta=meta, session_status=session, source=source, workspace_cookie_value=workspace_cookie_value
            )
            context["draft"] = get_review_draft(workspace)
            context["save_error"] = error.message
            return render_template(
                templates,
                request,
                "fragments/review_form_shell.html",
                context,
                workspace_cookie_value=workspace_cookie_value,
                no_store=True,
                noindex_header=True,
            )
        raise


def bills_page_context(request: Request) -> tuple[dict[str, Any], str | None]:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, repository = invoice_repository_for_request(request, session)
    invoices = repository.list_invoices()
    active_invoices = [invoice for invoice in invoices if not invoice.archived]
    categories = ["All", *sorted({invoice.category for invoice in active_invoices})]
    search = request.query_params.get("search", "").strip()
    active_category = request.query_params.get("category", "All")
    filtered = [
        invoice
        for invoice in active_invoices
        if (not search or search.lower() in f"{invoice.vendorName} {invoice.invoiceNumber} {invoice.category} {' '.join(item.description for item in invoice.lineItems)}".lower())
        and (active_category == "All" or invoice.category == active_category)
    ]
    context = {
        "search": search,
        "active_category": active_category,
        "categories": categories,
        "active_invoices": active_invoices,
        "filtered_invoices": filtered,
        "unpaid_total": sum(invoice.grossAmount for invoice in filtered if invoice.status != "Verified"),
        "due_soon": len(
            [invoice for invoice in filtered if invoice.dueDate and invoice.dueDate <= (today_utc().date().replace(day=25).isoformat())]
        ),
        "budget_utilization": (sum(invoice.grossAmount for invoice in active_invoices) / 11000) if active_invoices else 0,
        "source": source,
        "session": session,
    }
    return context, workspace_cookie_value


@app.get("/bills", response_class=HTMLResponse)
async def bills_page(request: Request) -> Response:
    session = session_status_from_request(request)
    meta = operational_meta(
        "Bills | Smart Bill Invoice Curator",
        "Search, filter, and inspect active invoice records before they move into archive.",
        "/bills",
    )
    page_context, workspace_cookie_value = bills_page_context(request)
    base_context = build_base_context(
        request,
        meta=meta,
        session_status=session,
        source=page_context["source"],
        workspace_cookie_value=workspace_cookie_value,
    )
    base_context.update(page_context)
    template_name = "fragments/bills_table.html" if htmx_request(request) else "pages/bills.html"
    return render_template(
        templates,
        request,
        template_name,
        base_context,
        workspace_cookie_value=workspace_cookie_value,
        no_store=True,
        noindex_header=True,
    )


@app.get("/bills/{invoice_id}/details", response_class=HTMLResponse)
async def bill_details(request: Request, invoice_id: str) -> Response:
    session = session_status_from_request(request)
    page_context, workspace_cookie_value = bills_page_context(request)
    invoice = next((item for item in page_context["filtered_invoices"] if item.id == invoice_id), None)
    if invoice is None:
        raise HTTPException(status_code=404)
    meta = operational_meta("Bills | Smart Bill Invoice Curator", "Bill details.", "/bills")
    context = build_base_context(request, meta=meta, session_status=session, source=page_context["source"])
    context["invoice"] = invoice
    return render_template(
        templates,
        request,
        "fragments/bill_details.html",
        context,
        workspace_cookie_value=workspace_cookie_value,
        no_store=True,
        noindex_header=True,
    )


def archive_page_context(request: Request) -> tuple[dict[str, Any], str | None]:
    session = session_status_from_request(request)
    _, _, workspace_cookie_value, source, repository = invoice_repository_for_request(request, session)
    invoices = repository.list_invoices()
    archived_invoices = [invoice for invoice in invoices if invoice.archived]
    status_filter = request.query_params.get("status", "All")
    search = request.query_params.get("search", "").strip()
    filtered = [
        invoice
        for invoice in archived_invoices
        if (status_filter == "All" or invoice.status == status_filter)
        and (not search or search.lower() in f"{invoice.vendorName} {invoice.invoiceNumber} {invoice.category}".lower())
    ]
    context = {
        "archived_invoices": archived_invoices,
        "filtered_invoices": filtered,
        "status_filter": status_filter,
        "search": search,
        "total_volume": sum(invoice.grossAmount for invoice in filtered),
        "flagged_count": len([invoice for invoice in filtered if invoice.flagged]),
        "source": source,
    }
    return context, workspace_cookie_value


@app.get("/archive", response_class=HTMLResponse)
async def archive_page(request: Request) -> Response:
    session = session_status_from_request(request)
    meta = operational_meta(
        "Archive | Smart Bill Invoice Curator",
        "Historical billing records with status filters and CSV export.",
        "/archive",
    )
    page_context, workspace_cookie_value = archive_page_context(request)
    base_context = build_base_context(
        request,
        meta=meta,
        session_status=session,
        source=page_context["source"],
        workspace_cookie_value=workspace_cookie_value,
    )
    base_context.update(page_context)
    template_name = "fragments/archive_table.html" if htmx_request(request) else "pages/archive.html"
    return render_template(
        templates,
        request,
        template_name,
        base_context,
        workspace_cookie_value=workspace_cookie_value,
        no_store=True,
        noindex_header=True,
    )


@app.get("/archive/export.csv")
async def archive_export(request: Request) -> Response:
    context, workspace_cookie_value = archive_page_context(request)
    response = PlainTextResponse(csv_escape_rows(context["filtered_invoices"]), media_type="text/csv")
    response.headers["Content-Disposition"] = 'attachment; filename="billcurator-archive.csv"'
    attach_workspace_cookie(response, workspace_cookie_value)
    response.headers.update({"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"})
    return response


@app.get("/api/session")
async def api_session_get(request: Request) -> Response:
    try:
        session_status = session_status_from_request(request)
        _, _, workspace_cookie_value = get_workspace_state(request)
        response = json_no_store(session_status.model_dump())
        attach_workspace_cookie(response, workspace_cookie_value)
        return response
    except Exception as error:
        return handle_route_error(error if isinstance(error, Exception) else Exception())


@app.post("/api/session")
async def api_session_post(request: Request) -> Response:
    try:
        assert_same_origin(request)
        enforce_rate_limit(key=f"session:post:{get_client_address(request)}", limit=8, window_ms=10 * 60_000)
        if get_auth_mode() != "legacy":
            raise HttpError(405, "Use /auth/login when Auth0 mode is enabled.", "auth_mode_forbidden")
        if not is_legacy_auth_configured():
            raise HttpError(
                503,
                "Legacy authentication is not configured. Set APP_USERNAME, APP_PASSWORD_HASH, and a 32+ character APP_SESSION_SECRET.",
                "auth_not_configured",
            )
        body = await read_json_body(request, get_settings().login_body_limit_bytes)
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        if not username or not password:
            raise HttpError(400, "username and password are required.", "invalid_payload")
        settings = get_settings()
        if username != (settings.app_username or "") or not verify_password(password, settings.app_password_hash or ""):
            raise HttpError(401, "Invalid credentials.", "invalid_credentials")
        token = create_session_token(username)
        if token is None:
            raise HttpError(503, "Application authentication is not configured.", "auth_not_configured")
        _, _, workspace_cookie_value = get_workspace_state(request)
        payload = SessionStatus(
            configured=True,
            authenticated=True,
            provider="legacy",
            subject=username,
            displayName=username,
            username=username,
            protection=get_workspace_protection(),
        )
        response = json_no_store(payload.model_dump())
        response.set_cookie(
            get_settings().session_cookie_name,
            token,
            httponly=True,
            samesite="lax",
            secure=get_settings().is_production,
            path="/",
            max_age=get_settings().session_duration_seconds,
        )
        attach_workspace_cookie(response, workspace_cookie_value)
        return response
    except Exception as error:
        return handle_route_error(error if isinstance(error, Exception) else Exception())


@app.delete("/api/session")
async def api_session_delete(request: Request) -> Response:
    try:
        assert_same_origin(request)
        enforce_rate_limit(key=f"session:delete:{get_client_address(request)}", limit=20, window_ms=10 * 60_000)
        if get_auth_mode() != "legacy":
            raise HttpError(405, "Use /auth/logout when Auth0 mode is enabled.", "auth_mode_forbidden")
        _, _, workspace_cookie_value = get_workspace_state(request)
        payload = SessionStatus(
            configured=is_legacy_auth_configured(),
            authenticated=False,
            protection=get_workspace_protection(),
            provider="legacy",
            username=None,
        )
        response = json_no_store(payload.model_dump())
        response.set_cookie(
            get_settings().session_cookie_name,
            "",
            httponly=True,
            samesite="lax",
            secure=get_settings().is_production,
            path="/",
            expires=0,
        )
        attach_workspace_cookie(response, workspace_cookie_value)
        return response
    except Exception as error:
        return handle_route_error(error if isinstance(error, Exception) else Exception())


@app.post("/api/extract")
async def api_extract(request: Request) -> Response:
    try:
        assert_same_origin(request)
        enforce_rate_limit(key=f"extract:{get_client_address(request)}", limit=8, window_ms=10 * 60_000)
        require_extraction_session(request)
        workspace_id, workspace, workspace_cookie_value = get_workspace_state(request)
        body = await read_json_body(request, get_settings().extract_body_limit_bytes)
        validated = validate_extract_payload(body)
        preview_url = None
        if validated.mimeType.startswith("image/"):
            _, encoded = validated.dataUrl.split(",", 1)
            preview_url = store_preview(workspace_id, workspace, base64.b64decode(encoded), validated.mimeType)
        draft = normalize_draft_extraction(
            await extract_invoice_draft(
                file_name=validated.fileName,
                mime_type=validated.mimeType,
                data_url=validated.dataUrl,
                preview_url=preview_url,
            )
        )
        set_workspace_draft(workspace, draft)
        response = json_no_store({"draft": draft.model_dump()})
        attach_workspace_cookie(response, workspace_cookie_value)
        return response
    except Exception as error:
        return handle_route_error(error if isinstance(error, Exception) else Exception())


@app.get("/api/invoices")
async def api_invoices_get(request: Request) -> Response:
    try:
        enforce_rate_limit(key=f"invoices:get:{get_client_address(request)}", limit=90, window_ms=60_000)
        require_database_session(request)
        _, _, workspace_cookie_value, source, repository = invoice_repository_for_request(
            request, session_status_from_request(request)
        )
        response = json_no_store({"source": source, "invoices": [invoice.model_dump() for invoice in repository.list_invoices()]})
        attach_workspace_cookie(response, workspace_cookie_value)
        return response
    except Exception as error:
        return handle_route_error(error if isinstance(error, Exception) else Exception())


@app.post("/api/invoices")
async def api_invoices_post(request: Request) -> Response:
    try:
        assert_same_origin(request)
        enforce_rate_limit(key=f"invoices:post:{get_client_address(request)}", limit=20, window_ms=10 * 60_000)
        require_database_session(request)
        body = await read_json_body(request, get_settings().invoice_body_limit_bytes)
        validated = validate_invoice_payload(InvoiceApiPayload.model_validate(body))
        invoice = validated.model_copy(update={"updatedAt": datetime.now(UTC).isoformat().replace("+00:00", "Z")})
        _, _, workspace_cookie_value, source, repository = invoice_repository_for_request(
            request, session_status_from_request(request)
        )
        saved = repository.save_invoice(invoice)
        response = json_no_store({"source": source, "invoice": saved.model_dump()})
        attach_workspace_cookie(response, workspace_cookie_value)
        return response
    except Exception as error:
        return handle_route_error(error if isinstance(error, Exception) else Exception())

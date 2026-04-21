from __future__ import annotations

import base64
import os
import socket
import threading
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

TEST_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9p4L1xkAAAAASUVORK5CYII="
)


def chromium_installed() -> bool:
    try:
        with sync_playwright() as playwright:
            return os.path.exists(playwright.chromium.executable_path)
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not chromium_installed(), reason="Playwright Chromium is not installed.")


def free_port() -> int:
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(1)
        return int(sock.getsockname()[1])


@pytest.fixture
def live_server(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    import app.main as main
    from app.config import get_settings

    port = free_port()
    monkeypatch.setenv("ENV", "test")
    monkeypatch.setenv("SITE_URL", f"http://127.0.0.1:{port}")
    monkeypatch.setattr(main, "initialize_database", lambda: None)
    get_settings.cache_clear()

    config = uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    while not server.started:
        pass

    yield f"http://127.0.0.1:{port}"

    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture
def page(browser: Browser) -> Iterator[Page]:
    context: BrowserContext = browser.new_context(viewport={"width": 1440, "height": 1200})
    page = context.new_page()
    yield page
    context.close()


def test_primary_pages_render_with_keyboard_access(page: Page, live_server: str) -> None:
    page.goto(f"{live_server}/")
    page.keyboard.press("Tab")
    assert page.locator(".skip-link").is_visible()

    page.goto(f"{live_server}/dashboard")
    assert page.get_by_role("heading", name="A finance command surface with clearer operational signal.").is_visible()
    assert page.locator(".mobile-nav__item").count() >= 5


def test_scan_upload_review_and_archive_capture_screenshots(
    page: Page,
    live_server: str,
    tmp_path: Path,
) -> None:
    upload_file = tmp_path / "invoice.png"
    upload_file.write_bytes(TEST_PNG_BYTES)

    page.goto(f"{live_server}/scan")
    page.set_input_files("#scan-file-input", str(upload_file))
    page.get_by_role("button", name="Process selection").click()
    page.wait_for_url(f"{live_server}/review")
    assert page.get_by_label("Vendor name").is_visible()

    review_shot = tmp_path / "review-page.png"
    page.screenshot(path=str(review_shot), full_page=True)

    page.get_by_role("button", name="Confirm & archive").click()
    page.wait_for_url(f"{live_server}/archive")
    archive_shot = tmp_path / "archive-page.png"
    page.screenshot(path=str(archive_shot), full_page=True)

    assert review_shot.exists()
    assert archive_shot.exists()

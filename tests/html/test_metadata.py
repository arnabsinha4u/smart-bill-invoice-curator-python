from __future__ import annotations

import json
from collections.abc import Callable
from contextlib import AbstractContextManager

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient

TestClientFactory = Callable[..., AbstractContextManager[TestClient]]


def test_home_page_includes_core_metadata_and_structured_data(client_factory: TestClientFactory) -> None:
    with client_factory() as client:
        response = client.get("/")

    soup = BeautifulSoup(response.text, "html.parser")
    ld_json = soup.find("script", attrs={"type": "application/ld+json"})
    canonical = soup.find("link", attrs={"rel": "canonical"})

    assert response.status_code == 200
    assert soup.title is not None
    assert soup.title.string == "Smart Bill Invoice Curator | Secure invoice workflow"
    assert canonical is not None
    assert canonical["href"] == "http://testserver/"
    og_title = soup.find("meta", attrs={"property": "og:title"})
    twitter_card = soup.find("meta", attrs={"name": "twitter:card"})
    assert og_title is not None
    assert twitter_card is not None
    assert og_title["content"] == soup.title.string
    assert twitter_card["content"] == "summary_large_image"
    assert ld_json is not None
    assert json.loads(ld_json.string or "")["name"] == "Smart Bill Invoice Curator"


def test_dashboard_page_is_marked_noindex(client_factory: TestClientFactory) -> None:
    with client_factory() as client:
        response = client.get("/dashboard")

    soup = BeautifulSoup(response.text, "html.parser")
    robots = soup.find("meta", attrs={"name": "robots"})

    assert response.status_code == 200
    assert response.headers["X-Robots-Tag"] == "noindex, nofollow"
    assert robots is not None
    assert robots["content"] == "noindex,nofollow"


def test_robots_sitemap_and_manifest_routes_match_seo_contract(client_factory: TestClientFactory) -> None:
    with client_factory() as client:
        robots = client.get("/robots.txt")
        sitemap = client.get("/sitemap.xml")
        manifest = client.get("/manifest.webmanifest")

    assert robots.status_code == 200
    assert "Disallow: /dashboard" in robots.text
    assert "Sitemap: http://testserver/sitemap.xml" in robots.text
    assert sitemap.status_code == 200
    assert "<loc>http://testserver/</loc>" in sitemap.text
    assert manifest.status_code == 200
    assert manifest.json()["icons"][0]["src"] == "/icon.svg"

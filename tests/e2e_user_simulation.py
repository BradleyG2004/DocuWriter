"""Browser end-to-end simulation of the DocuWriter UI (Playwright, not collected by pytest).

Starts the mock Ollama server and the app, then drives Chromium through the
demo: load, fill (streamed), RAG badges, comment + regenerate, preview,
validate & download, session resume after reload, and the "LLM down" toast.

    pip install playwright && playwright install chromium
    python tests/e2e_user_simulation.py
"""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator

import requests
from playwright.sync_api import Page, expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
APP_PORT = 8765
DOWN_PORT = 8766


def wait_http(url: str, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if requests.get(url, timeout=1).status_code < 500:
                return
        except requests.RequestException:
            pass
        time.sleep(0.2)
    raise TimeoutError(url)


@contextmanager
def server(port: int, ollama_host: str) -> Iterator[str]:
    env = {**os.environ, "OLLAMA_HOST": ollama_host, "MAX_RETRIES": "0",
           "DOCUWRITER_DATA_DIR": tempfile.mkdtemp(prefix="dw-e2e-"), "PYTHONPATH": str(ROOT / "src")}
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "docuwriter.web:app", "--port", str(port)], env=env, cwd=ROOT)
    try:
        wait_http(f"http://127.0.0.1:{port}/api/config/llm")
        yield f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        process.wait(10)


def happy_path(page: Page, base: str) -> None:
    page.goto(base, wait_until="networkidle")
    expect(page.locator("#empty-state")).to_be_visible()
    assert "Marqueur" not in page.content() and "Lorem" not in page.content()

    page.click("#empty-demo")
    expect(page.locator("#paper .zone")).to_have_count(9)
    names = page.locator(".zone-name").all_inner_texts()
    assert names[0] == "1. Overview", names

    page.locator(".zone-head").nth(3).click()
    expect(page.locator("#paper .zone.is-active")).to_have_count(1)

    page.click("#fill-btn")
    expect(page.locator("#fill-btn")).to_be_enabled(timeout=60_000)
    expect(page.locator(".zone-item[data-state='filled']")).to_have_count(9)
    expect(page.locator(".zone-badges .chip-success").first).to_be_visible()

    page.locator(".zone-head").nth(1).click()
    page.fill(".zone-detail input", "Mention the EKS cluster")
    page.click(".comment-form button")
    expect(page.locator("#regen-commented")).to_be_visible()
    page.click("#regen-commented")
    expect(page.locator("#regen-commented")).to_be_hidden(timeout=60_000)

    page.click("#preview-btn")
    expect(page.locator(".modal iframe")).to_be_visible(timeout=30_000)
    with page.expect_download() as download:
        page.click(".modal-footer .btn-primary")
    assert download.value.suggested_filename.startswith("completed_")

    page.reload(wait_until="networkidle")
    expect(page.locator(".zone-item[data-state='filled']")).to_have_count(9)
    expect(page.locator("#doc-status")).to_have_text("Validated")


def llm_down(page: Page, base: str) -> None:
    page.goto(base, wait_until="networkidle")
    page.click("#empty-demo")
    page.click("#fill-btn")
    toast = page.locator(".toast-error")
    expect(toast).to_contain_text("Ollama unavailable", timeout=30_000)
    expect(toast.locator("button", has_text="Retry")).to_be_visible()
    expect(page.locator(".zone--pending, #fill-btn .spinner")).to_have_count(0)


def main() -> None:
    mock = subprocess.Popen([sys.executable, str(ROOT / "tests" / "mock_ollama_server.py")])
    try:
        wait_http("http://127.0.0.1:11435/api/tags")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            with server(APP_PORT, "http://127.0.0.1:11435") as base:
                happy_path(browser.new_page(accept_downloads=True), base)
            with server(DOWN_PORT, "http://127.0.0.1:9") as base:
                llm_down(browser.new_page(), base)
            browser.close()
        print("E2E OK")
    finally:
        mock.terminate()


if __name__ == "__main__":
    main()

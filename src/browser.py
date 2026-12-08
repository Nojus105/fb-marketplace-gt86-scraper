import argparse
from pathlib import Path
from playwright.sync_api import sync_playwright
from src.config import load_config

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _context_kwargs(state_path: Path) -> dict:
    kwargs = {
        "viewport": {"width": 1366, "height": 900},
        "locale": "en-US",
        "user_agent": USER_AGENT,
    }
    if state_path.exists():
        kwargs["storage_state"] = str(state_path)
    return kwargs


def create_context(playwright, state_path: Path, headless: bool = True):
    browser = playwright.chromium.launch(headless=headless)
    context = browser.new_context(**_context_kwargs(state_path))
    return browser, context


async def create_async_context(playwright, state_path: Path, headless: bool = True):
    browser = await playwright.chromium.launch(headless=headless)
    context = await browser.new_context(**_context_kwargs(state_path))
    return browser, context


def interactive_login(state_path: Path) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser, context = create_context(p, state_path, headless=False)
        page = context.new_page()
        page.goto("https://www.facebook.com/marketplace/", wait_until="domcontentloaded")
        input("Log in, accept cookies, set radius to 500 km, then press Enter...")
        context.storage_state(path=str(state_path))
        browser.close()


def verify_session(state_path: Path) -> bool:
    if not state_path.exists():
        return False
    with sync_playwright() as p:
        browser, context = create_context(p, state_path, headless=True)
        page = context.new_page()
        page.goto("https://www.facebook.com/marketplace/", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(3000)
        cookies = {c["name"] for c in context.cookies("https://www.facebook.com")}
        has_login_form = page.locator('input[name="email"], input[name="pass"]').count() > 0
        has_join_modal = page.get_by_text("Join Facebook Marketplace").count() > 0
        authenticated = (
            {"c_user", "xs"}.issubset(cookies)
            and "/login" not in page.url
            and not has_login_form
            and not has_join_modal
        )
        browser.close()
        return authenticated


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    if not args.verify:
        interactive_login(cfg.paths.state_file)
        print(f"Saved Playwright state to {cfg.paths.state_file}")

    print(f"Session valid: {verify_session(cfg.paths.state_file)}")
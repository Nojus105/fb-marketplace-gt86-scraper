import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright
from src.config import load_config

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

SAME_SITE_MAP = {
    "no_restriction": "None",
    "none": "None",
    "lax": "Lax",
    "strict": "Strict",
}


def convert_cookies_to_state(raw_cookies_path: Path, state_path: Path) -> None:
    raw = json.loads(raw_cookies_path.read_text(encoding="utf-8"))
    cookies = []
    for c in raw:
        same_site = SAME_SITE_MAP.get(str(c.get("sameSite", "")).lower(), "Lax")
        expires = c.get("expirationDate", c.get("expires", -1))
        cookies.append({
            "name": c["name"],
            "value": c["value"],
            "domain": c["domain"],
            "path": c.get("path", "/"),
            "expires": float(expires) if expires is not None else -1,
            "httpOnly": bool(c.get("httpOnly", False)),
            "secure": True if same_site == "None" else bool(c.get("secure", True)),
            "sameSite": same_site,
        })

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"cookies": cookies, "origins": []}, indent=2),
        encoding="utf-8",
    )


def create_context(playwright, state_path: Path, headless: bool = True):
    browser = playwright.chromium.launch(headless=headless)
    kwargs = {
        "viewport": {"width": 1366, "height": 900},
        "locale": "en-US",
        "user_agent": USER_AGENT,
    }
    if state_path.exists():
        kwargs["storage_state"] = str(state_path)
    context = browser.new_context(**kwargs)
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
        authenticated = "c_user" in cookies and "/login" not in page.url
        browser.close()
        return authenticated


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-cookies", type=Path)
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()

    cfg = load_config()
    if args.from_cookies:
        convert_cookies_to_state(args.from_cookies, cfg.paths.state_file)
        print(f"Saved Playwright state to {cfg.paths.state_file}")
    elif args.interactive:
        interactive_login(cfg.paths.state_file)
        print(f"Saved Playwright state to {cfg.paths.state_file}")

    if args.verify or args.from_cookies or args.interactive:
        ok = verify_session(cfg.paths.state_file)
        print(f"Session valid: {ok}")
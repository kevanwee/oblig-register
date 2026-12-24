import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

WIDTHS = (360, 375, 768, 1280)
THEMES = ("light", "dark")


def check(browser, url, width, theme, shots):
    problems = []
    context = browser.new_context(
        viewport={"width": width, "height": 900}, color_scheme=theme, reduced_motion="reduce"
    )
    page = context.new_page()
    page.on("pageerror", lambda error: problems.append(f"script error: {error}"))
    page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
    page.on("requestfailed", lambda r: problems.append(f"failed request: {r.url}"))
    page.on("request", lambda r: urlsplit(r.url).netloc != urlsplit(url).netloc
            and problems.append(f"request to another site: {r.url}"))
    page.on("response", lambda r: r.status >= 400 and problems.append(f"{r.status}: {r.url}"))
    page.goto(url, wait_until="networkidle")
    if shots:
        page.screenshot(path=shots / f"{width}-{theme}.png", full_page=True)
    for number in range(page.locator("button").count()):
        button = page.locator("button").nth(number)
        if button.is_visible() and button.is_enabled():
            button.click()
        overflow = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        if overflow > 0:
            problems.append(f"{overflow}px wider than the screen after button {number}")
    for target in page.eval_on_selector_all(
        "a[href^='#']", "links => links.map(link => link.getAttribute('href'))"
    ):
        if not page.locator(target).count():
            problems.append(f"link to a missing section: {target}")
    context.close()
    return [f"{width} {theme}: {problem}" for problem in problems]


def main(url, browser_path, shots=None):
    shots = Path(shots) if shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=browser_path)
        problems = [
            problem
            for width in WIDTHS
            for theme in THEMES
            for problem in check(browser, url, width, theme, shots)
        ]
        browser.close()
    print("\n".join(problems) or f"no problems at {url}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))

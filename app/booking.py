from playwright.sync_api import sync_playwright
from dotenv import load_dotenv
import os, time

load_dotenv()
BASE = os.getenv("LEGACY_BASE", "https://liv.lan.jp/padel")

def login_and_book(login_id: str, password: str, booking_url_path: str) -> bool:
    """Very rough stub:
    - go to login page
    - fill id/pass (adjust selectors to real names)
    - navigate to booking URL/path for the slot
    - click the final confirm button
    - return True if confirmation text appears
    """
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page()
        # 1) login
        page.goto(f"{BASE}/sp/login.php", wait_until="networkidle")
        # TODO: inspect actual input names/selectors
        page.fill('input[name="id"]', login_id)
        page.fill('input[name="pass"]', password)
        page.click('button[type="submit"]')
        page.wait_for_load_state("networkidle")
        # 2) navigate to slot-specific URL or click the cell's button
        page.goto(f"{BASE}{booking_url_path}", wait_until="networkidle")
        # TODO: click confirm
        # page.click("text=予約する")  # example
        # page.wait_for_load_state("networkidle")
        html = page.content()
        browser.close()
        # TODO: inspect 'html' for a success token/text
        return True

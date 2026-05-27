import csv
import time
import requests
import pandas as pd
from bs4 import BeautifulSoup
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright
 
BASE_URL = "https://hdh-web.ucsd.edu/dining/apps/diningservices"
HEADERS = {"User-Agent": "Mozilla/5.0"}
 
 
# ── Step 1: Get all venues ────────────────────────────────────────────────────
 
def get_venues():
    """Scrape the main restaurants page for all venue IDs."""
    print("Fetching venue list...")
    resp = requests.get(f"{BASE_URL}/Restaurants/Restaurants", headers=HEADERS)
    soup = BeautifulSoup(resp.text, "html.parser")
 
    venues = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "Venue_V3" in href:
            params = parse_qs(urlparse(href).query)
            venues.append({
                "name": a.text.strip(),
                "locId": params.get("locId", [None])[0],
                "locDetID": params.get("locDetID", [None])[0],
            })
 
    print(f"  Found {len(venues)} venues.\n")
    return venues
 
 
# ── Step 2: Get menu item links + context (station, meal period) ──────────────
 
def get_menu_items(loc_id, loc_det_id):
    """
    Use Playwright to load the JS-rendered venue menu page and collect:
      - item name
      - nutrition URL
      - station (e.g. 'Taqueria')
      - meal period ('Breakfast', 'Lunch', 'Dinner')
    Iterates over dayNum 0-2 to capture all meal periods.
    """
    items = []
    seen_rec_ids = set()
 
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
 
        for day_num in range(3):
            url = f"{BASE_URL}/Restaurants/Venue_V3?locId={loc_id}&locDetID={loc_det_id}&dayNum={day_num}"
            page.goto(url, wait_until="networkidle")
 
            # Parse the rendered HTML with BeautifulSoup for easy traversal
            soup = BeautifulSoup(page.content(), "html.parser")
 
            current_meal = None
            current_station = None
 
            for tag in soup.find_all(["h2", "h3", "a"]):
                # Detect meal period from <h2> headings
                if tag.name == "h2":
                    text = tag.text.strip()
                    if "Breakfast" in text:
                        current_meal = "Breakfast"
                    elif "Lunch" in text:
                        current_meal = "Lunch"
                    elif "Dinner" in text:
                        current_meal = "Dinner"
 
                # Detect station from <h3> headings
                elif tag.name == "h3":
                    current_station = tag.text.strip()
 
                # Collect item links
                elif tag.name == "a":
                    href = tag.get("href", "")
                    if "Nutritionfacts2" not in href:
                        continue
                    # Skip duplicate plain anchors (href="#")
                    if not href.startswith("http") and not href.startswith("/"):
                        continue
 
                    rec_id = parse_qs(urlparse(href).query).get("recId", [None])[0]
                    if not rec_id or rec_id in seen_rec_ids:
                        continue
                    seen_rec_ids.add(rec_id)
 
                    full_url = href if href.startswith("http") else "https://hdh-web.ucsd.edu" + href
                    items.append({
                        "item_name": tag.text.strip(),
                        "url": full_url,
                        "station": current_station,
                        "meal_period": current_meal,
                    })
 
        browser.close()
 
    return items
 
 
# ── Step 3: Scrape price from venue page ───
 
def get_prices(loc_id, loc_det_id):
    """
    Scrape item prices directly from the venue page HTML.
    Returns a dict mapping recId -> price string.
    """
    # Prices remain consistent across days; dayNum=0 is sufficient
    url = f"{BASE_URL}/Restaurants/Venue_V3?locId={loc_id}&locDetID={loc_det_id}&dayNum=0"
    resp = requests.get(url, headers=HEADERS)
    soup = BeautifulSoup(resp.text, "html.parser")
 
    prices = {}
    seen_rec_ids = set()
 
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if "Nutritionfacts2" not in href:
            continue
        if not href.startswith("http") and not href.startswith("/"):
            continue
 
        rec_id = parse_qs(urlparse(href).query).get("recId", [None])[0]
        if not rec_id or rec_id in seen_rec_ids:
            continue
        seen_rec_ids.add(rec_id)
 
        # Walk up the DOM tree to find the price string
        price = None
        for parent in a.parents:
            if parent.name in ["li", "div", "td", "article", "section"]:
                for text in parent.stripped_strings:
                    if text.startswith("$"):
                        price = text.strip()
                        break
                if price:
                    break
 
        prices[rec_id] = price if price else "N/A"
 
    return prices
 
 
# ── Step 4: Scrape nutrition facts for one item ───────────────────────────────
 
def scrape_nutrition(item_name, url):
    """Fetch and parse a single nutrition facts page."""
    resp = requests.get(url, headers=HEADERS)
    soup = BeautifulSoup(resp.text, "html.parser")
 
    data = {"item_name": item_name, "url": url}
 
    # Serving size
    serving = soup.find(string=lambda t: t and "Serving Size" in t)
    data["serving_size"] = serving.strip() if serving else ""
 
    # Calories
    cal_table = soup.find("table")
    if cal_table:
        for row in cal_table.find_all("tr"):
            cells = row.find_all(["th", "td"])
            if len(cells) >= 2 and cells[0].text.strip() == "Calories":
                data["calories"] = cells[1].text.strip()
                break
 
    # Macros and nutrients
    nutrient_map = {
        "Total Fat":      "total_fat_g",
        "Sat. Fat":       "sat_fat_g",
        "Trans Fat":      "trans_fat_g",
        "Cholesterol":    "cholesterol_mg",
        "Sodium":         "sodium_mg",
        "Tot. Carb.":     "total_carb_g",
        "Dietary Fiber":  "fiber_g",
        "Sugars":         "sugars_g",
        "Protein":        "protein_g",
    }
    nutrient_table = soup.find_all("table")[1] if len(soup.find_all("table")) > 1 else None
    if nutrient_table:
        for row in nutrient_table.find_all("tr"):
            for cell in row.find_all("td"):
                cell_text = cell.text.strip().replace("\xa0", " ")
                for label, key in nutrient_map.items():
                    if cell_text.startswith(label):
                        data[key] = cell_text.replace(label, "").strip()
                        break
 
    # Ingredients — sanitize embedded quotes and newlines for CSV safety
    ing_header = soup.find("h2", string="Ingredients")
    if ing_header:
        raw = ing_header.find_next_sibling("p")
        if raw:
            ingredients = raw.text.strip()
            ingredients = ingredients.replace('"', "'").replace('\n', ' ').replace('\r', ' ')
            data["ingredients"] = ingredients
 
    # Allergens
    allergens = [
        img["title"] for img in soup.find_all("img", title=True)
        if "Contains" in img.get("title", "")
    ]
    data["allergens"] = "; ".join(allergens) if allergens else ""
 
    return data
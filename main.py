from utils import *
from urllib.parse import urlparse, parse_qs

def main():

    all_results = []
    venues = get_venues()

    for v_idx, venue in enumerate(venues, 1):
        print(f"[{v_idx}/{len(venues)}] Scraping: {venue['name']} (locId={venue['locId']})")

        # Get menu items with context (station + meal period) via Playwright
        items = get_menu_items(venue["locId"], venue["locDetID"])
        print(f"  Found {len(items)} unique menu items.")

        # Get prices via plain requests (faster)
        prices = get_prices(venue["locId"], venue["locDetID"])

        # Scrape nutrition for each item
        for item in items:
            print(f"    Scraping: {item['item_name']}")
            try:
                nutrition = scrape_nutrition(item["item_name"], item["url"])

                # Extract recId from URL to look up price
                rec_id = parse_qs(urlparse(item["url"]).query).get("recId", [None])[0]

                # Combine all data
                nutrition["venue"]       = venue["name"]
                nutrition["station"]     = item["station"]
                nutrition["meal_period"] = item["meal_period"]
                nutrition["price"]       = prices.get(rec_id, "N/A")

                all_results.append(nutrition)
            except Exception as e:
                print(f"    ERROR scraping {item['item_name']}: {e}")

            # IMPORTANT - Do not overwhelmn UCSD's servers
            time.sleep(0.5)  

        print()

    # ── Save to CSV ───────────────────────────────────────────────────────────
    if not all_results:
        print("No results scraped. Check your network connection or venue URLs.")

    # Define column order
    columns = [
        "item_name", "venue", "station", "meal_period", "price",
        "serving_size", "calories",
        "total_fat_g", "sat_fat_g", "trans_fat_g",
        "cholesterol_mg", "sodium_mg",
        "total_carb_g", "fiber_g", "sugars_g",
        "protein_g", "ingredients", "allergens", "url",
    ]

    df = pd.DataFrame(all_results)

    # Add any missing columns as empty strings
    for col in columns:
        if col not in df.columns:
            df[col] = ""

    df = df[columns]

    # Remove duplicates by URL (unique per recId)
    df = df.drop_duplicates(subset=["url"])

    # Save with QUOTE_ALL to prevent CSV column misalignment in Excel
    df.to_csv("ucsd_nutrition_final.csv", index=False, quoting=csv.QUOTE_ALL)

    print(f"Done! Scraped {len(df)} unique items across {len(venues)} venues.")
    print("Saved to ucsd_nutrition_final.csv")

if __name__ == "__main__":
    main()
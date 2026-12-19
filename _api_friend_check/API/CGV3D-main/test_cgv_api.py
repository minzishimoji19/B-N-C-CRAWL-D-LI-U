
import httpx
import json
from datetime import datetime

BASE_URL = "https://www.cgv.vn/en"

HEADERS = {
    "User-Agent": "CGV Cinema/2.9.4 (iPhone; iOS 18.3.1; Scale/3.00)"
}

def test_cinema_schedule(cinema_id, date):
    endpoint = (
        f"/cinemas/catalog_mobile/siteschedules/"
        f"id/{cinema_id}/date/{date}"
    )

    print(f"TEST: CINEMA SCHEDULE - {cinema_id}")
    print("=" * 60)

    try:
        response = httpx.get(
            BASE_URL + endpoint,
            headers=HEADERS,
            timeout=20,
            follow_redirects=True
        )

        print("HTTP Status:", response.status_code)
        response.raise_for_status()

        data = response.json()

        for day in data.get("data", []):
            print("\nDate:", day.get("date"))

            for movie in day.get("movies", []):
                print(f"\n🎬 {movie.get('name')}")
                print("SKU:", movie.get("sku"))

                for language in movie.get("languages", []):
                    print("  Language:", language.get("name"))

                    for session in language.get("sessions", []):
                        print(
                            f"    {session.get('time')} | "
                            f"{session.get('room')} | "
                            f"{session.get('code')} | "
                            f"Remaining seats: "
                            f"{session.get('remaining_seats')} | "
                            f"Session ID: {session.get('id')}"
                        )

    except Exception as e:
        print("ERROR:", repr(e))


if __name__ == "__main__":
    # CGV CT Plaza
    cinema_id = "006"

    # Ngày hiện tại, định dạng DDMMYYYY
    date = datetime.now().strftime("%d%m%Y")

    test_cinema_schedule(cinema_id, date)

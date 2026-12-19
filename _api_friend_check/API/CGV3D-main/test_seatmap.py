
import sys
import json
import getpass
from pathlib import Path
from collections import Counter

import httpx

# =========================================================
# 1. IMPORT CGV MCP
# =========================================================

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from cgv_mcp.server import (
    BASE_API_URL,
    USER_AGENT,
    X_DEVICE,
    generate_signature,
)


# =========================================================
# 2. LOGIN CGV
# =========================================================

def login_cgv(client, email, password):
    print("\n=== CGV LOGIN ===")

    signature = generate_signature(f"{email}{password}")

    payload = {
        "password": password,
        "auto": 0,
        "signature": signature,
        "email": email,
    }

    headers = {
        "User-Agent": USER_AGENT,
        "X-Device": X_DEVICE,
        "Content-Type": "application/x-www-form-urlencoded",
    }

    response = client.post(
        f"{BASE_API_URL}/api/customer/login",
        headers=headers,
        data=payload,
    )

    print("Login HTTP Status:", response.status_code)

    if response.status_code != 200:
        print("Login failed.")
        print("Response:", response.text[:2000])
        return None

    result = response.json()

    if result.get("errors"):
        print("Login errors:", result["errors"])
        return None

    login_data = result.get("data")

    if not isinstance(login_data, dict):
        print("Unexpected login response structure.")
        print("Response keys:", list(result.keys()))
        return None

    print("Login successful.")
    print("Login data keys:", list(login_data.keys()))

    return login_data


# =========================================================
# 3. EXTRACT CUSTOMER ID AND TOKEN
# =========================================================

def extract_login_info(login_data):
    customer_id = login_data.get("entity_id")
    access_token = login_data.get("access_token")

    if customer_id is None:
        print("Missing entity_id in login response.")
        return None, None

    if not access_token:
        print("Missing access_token in login response.")
        return None, None

    return str(customer_id), str(access_token)


# =========================================================
# 4. FETCH SEAT MAP
# =========================================================

def fetch_seatmap(
    client,
    cinema_id,
    customer_id,
    token,
    date,
    session_id,
):
    print("\n=== FETCH SEAT MAP ===")

    # Signature riêng cho API Seat Map
    signature = generate_signature(
        f"{cinema_id}{session_id}{customer_id}"
    )

    headers = {
        "User-Agent": USER_AGENT,
        "U-Token": token,
        "X-Device": X_DEVICE,
        "Content-Type": "application/x-www-form-urlencoded",
    }

    payload = {
        "cinema_id": cinema_id,
        "customer_id": customer_id,
        "date": date,
        "session_id": session_id,
        "signature": signature,
    }

    response = client.post(
        f"{BASE_API_URL}/api/ticket/seatmap",
        headers=headers,
        data=payload,
    )

    print("Seat Map HTTP Status:", response.status_code)

    if response.status_code != 200:
        print("Seat map request failed.")
        print("Response:", response.text[:2000])
        return None

    result = response.json()

    if result.get("errors"):
        print("Seat map errors:", result["errors"])
        return None

    return result


# =========================================================
# 5. SAVE JSON
# =========================================================

def save_seatmap(result):
    output_path = PROJECT_ROOT / "seatmap_result.json"

    with output_path.open("w", encoding="utf-8") as file:
        json.dump(
            result,
            file,
            ensure_ascii=False,
            indent=2,
        )

    print("\nFull seat map saved to:", output_path)


# =========================================================
# 6. ANALYZE SEAT MAP
# =========================================================

def analyze_seatmap(result):
    print("\n=== SEAT MAP SUMMARY ===")

    data = result.get("data")

    if isinstance(data, list):
        rows = data

    elif isinstance(data, dict):
        rows = data.get("rows", [])

    else:
        rows = []

    if not rows:
        print("No rows found in expected structure.")
        print("Top-level keys:", list(result.keys()))
        print("Please inspect seatmap_result.json.")
        return

    total_rows = len(rows)
    total_positions = 0
    actual_seats = 0
    placeholders = 0

    seat_types = Counter()
    statuses = Counter()
    prices = []

    row_details = []

    for row_index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue

        row_name = (
            row.get("row")
            or row.get("name")
            or row.get("row_name")
            or f"Index {row_index}"
        )

        seats = row.get("seats", [])

        if not isinstance(seats, list):
            continue

        total_positions += len(seats)

        row_actual = 0
        row_placeholder = 0

        for seat in seats:
            if not isinstance(seat, dict):
                continue

            # Ghế thật có ID.
            # Placeholder được giữ lại để bảo toàn layout.
            if seat.get("id") is not None:
                actual_seats += 1
                row_actual += 1

                seat_type = (
                    seat.get("seat_type_name")
                    or seat.get("type")
                    or seat.get("name")
                    or "Unknown"
                )

                status = seat.get("status", "Unknown")

                seat_types[seat_type] += 1
                statuses[status] += 1

                price = seat.get("price")

                if isinstance(price, (int, float)):
                    prices.append(price)

            else:
                placeholders += 1
                row_placeholder += 1

        row_details.append({
            "row": row_name,
            "positions": len(seats),
            "actual_seats": row_actual,
            "placeholders": row_placeholder,
        })

    print("Total rows:", total_rows)
    print("Total positions:", total_positions)
    print("Actual seats:", actual_seats)
    print("Placeholder positions:", placeholders)

    print("\n=== ROW DETAILS ===")

    for row in row_details:
        print(
            f"Row {row['row']}: "
            f"{row['positions']} positions | "
            f"{row['actual_seats']} actual seats | "
            f"{row['placeholders']} placeholders"
        )

    print("\n=== SEAT TYPES ===")

    for name, count in seat_types.items():
        print(f"{name}: {count}")

    print("\n=== SEAT STATUSES ===")

    for name, count in statuses.items():
        print(f"{name}: {count}")

    print("\n=== PRICE RANGE ===")

    if prices:
        print("Minimum price:", min(prices))
        print("Maximum price:", max(prices))
        print("Unique prices:", sorted(set(prices)))
    else:
        print("No numeric prices found.")

    print("\n=== RAW DATA STRUCTURE ===")
    print("Data type:", type(data).__name__)


# =========================================================
# 7. MAIN
# =========================================================

def main():
    print("=== CGV SEAT MAP TEST ===")

    email = input("CGV Email: ").strip()
    password = getpass.getpass("CGV Password: ")

    cinema_id = input("Cinema ID: ").strip()
    session_id = input("Session ID: ").strip()
    date = input("Show date (YYYYMMDD): ").strip()

    if not date.isdigit() or len(date) != 8:
        print("Invalid date. Expected YYYYMMDD.")
        return

    try:
        with httpx.Client(timeout=30.0) as client:

            # Login
            login_data = login_cgv(
                client,
                email,
                password,
            )

            if login_data is None:
                return

            # Extract authentication information
            customer_id, token = extract_login_info(login_data)

            if not customer_id or not token:
                print("Cannot extract authentication information.")
                return

            print("Customer ID found (entity_id).")
            print("Access token found (hidden).")

            # Fetch seat map
            result = fetch_seatmap(
                client=client,
                cinema_id=cinema_id,
                customer_id=customer_id,
                token=token,
                date=date,
                session_id=session_id,
            )

            if result is None:
                return

            # Save complete response
            save_seatmap(result)

            # Analyze response
            analyze_seatmap(result)

            print("\n=== TEST COMPLETED ===")

    except httpx.RequestError as error:
        print("\nConnection error:", error)

    except json.JSONDecodeError:
        print("\nCGV returned invalid JSON.")

    except Exception as error:
        print(
            "\nUnexpected error:",
            type(error).__name__,
            str(error),
        )


if __name__ == "__main__":
    main()

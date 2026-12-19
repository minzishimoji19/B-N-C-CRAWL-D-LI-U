
import asyncio
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright


# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

OUTPUT_DIR = BASE_DIR / "cgv_capture"
PROFILE_DIR = BASE_DIR / "cgv_pw_profile"

MAX_RESPONSE_SIZE = 10 * 1024 * 1024  # 10 MB

TRACKED_RESOURCE_TYPES = {
    "document",
    "xhr",
    "fetch",
}

CGV_DOMAINS = {
    "cgv.vn",
}

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ============================================================
# HELPERS
# ============================================================

def is_cgv_domain(host: str) -> bool:
    host = (host or "").lower().split(":")[0]

    return (
        host in CGV_DOMAINS
        or host.endswith(".cgv.vn")
    )


def safe_url(url: str) -> str:
    """
    Remove query strings and fragments.
    Never persist URL query parameters.
    """
    parsed = urlsplit(url)

    return (
        f"{parsed.scheme}://"
        f"{parsed.netloc}"
        f"{parsed.path}"
    )


def safe_filename(value: str) -> str:
    value = re.sub(
        r"[^a-zA-Z0-9_-]",
        "_",
        value,
    )

    return value[:100] or "unknown"


def is_text_response(
    content_type: str,
    body: bytes,
) -> bool:

    content_type = (content_type or "").lower()

    known_types = (
        "json",
        "text/",
        "javascript",
        "xml",
        "html",
        "graphql",
    )

    if any(item in content_type for item in known_types):
        return True

    sample = body[:300].lstrip()

    return sample.startswith(
        (
            b"{",
            b"[",
            b"<",
        )
    )


def parse_response_body(body: bytes):
    """
    Return JSON when possible, otherwise decoded text.
    """
    decoded = body.decode(
        "utf-8-sig",
        errors="replace",
    )

    try:
        return json.loads(decoded), "json"

    except json.JSONDecodeError:
        return decoded, "txt"


# ============================================================
# MAIN
# ============================================================

async def main():

    capture_count = 0
    response_tasks = []
    seen_responses = set()

    session_id = datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    session_dir = OUTPUT_DIR / session_id
    session_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    print("=" * 72)
    print("CGV PLAYWRIGHT NETWORK PROBE")
    print("=" * 72)

    # --------------------------------------------------------
    # Start browser
    # --------------------------------------------------------

    async with async_playwright() as playwright:

        context = await playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            viewport={
                "width": 1440,
                "height": 900,
            },
            args=[
                "--disable-background-timer-throttling",
            ],
        )

        # ----------------------------------------------------
        # Response handler
        # ----------------------------------------------------

        async def capture_response(response):

            nonlocal capture_count

            try:
                request = response.request

                resource_type = request.resource_type
                method = request.method

                parsed = urlsplit(response.url)
                host = parsed.hostname or ""
                path = parsed.path

                content_type = response.headers.get(
                    "content-type",
                    "unknown",
                )

                # Ignore irrelevant resource types.
                if resource_type not in TRACKED_RESOURCE_TYPES:
                    return

                # Log API/navigation traffic from all domains.
                print(
                    f"[NETWORK] "
                    f"{method:7} "
                    f"{response.status:3} "
                    f"{resource_type:8} "
                    f"{content_type[:28]:28} "
                    f"{host}{path}"
                )

                # Only persist CGV-owned response bodies.
                if not is_cgv_domain(host):
                    return

                body = await response.body()

                if len(body) > MAX_RESPONSE_SIZE:
                    print(
                        "[SKIP] Response too large: "
                        f"{len(body)} bytes"
                    )
                    return

                if not is_text_response(content_type, body):
                    print("[SKIP] Binary CGV response")
                    return

                payload, extension = parse_response_body(body)

                capture_count += 1

                filename = (
                    f"{capture_count:04d}_"
                    f"{method}_"
                    f"{safe_filename(path)}."
                    f"{extension}"
                )

                output = {
                    "captured_at": datetime.now().isoformat(),
                    "method": method,
                    "url": safe_url(response.url),
                    "status": response.status,
                    "resource_type": resource_type,
                    "content_type": content_type,
                    "response_size": len(body),
                    "payload": payload,
                }

                output_path = session_dir / filename

                output_path.write_text(
                    json.dumps(
                        output,
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )

                print(
                    f"[SAVED] {filename} "
                    f"({len(body)} bytes)"
                )

            except Exception as exc:
                print(
                    "[CAPTURE ERROR] "
                    f"{type(exc).__name__}: {exc}"
                )

        # ----------------------------------------------------
        # Page event handlers
        # ----------------------------------------------------

        def attach_page(page):

            print(
                f"\n[PAGE] New browser page: {page.url}"
            )

            def on_response(response):

                # Avoid registering the same response twice.
                key = id(response)

                if key in seen_responses:
                    return

                seen_responses.add(key)

                task = asyncio.create_task(
                    capture_response(response)
                )

                response_tasks.append(task)

            page.on("response", on_response)

            def on_request_failed(request):

                parsed = urlsplit(request.url)
                host = parsed.hostname or ""

                if is_cgv_domain(host):
                    print(
                        f"[FAILED] {request.method} "
                        f"{safe_url(request.url)} "
                        f"-> {request.failure}"
                    )

            page.on(
                "requestfailed",
                on_request_failed,
            )

            def on_websocket(websocket):

                parsed = urlsplit(websocket.url)
                host = parsed.hostname or ""

                if is_cgv_domain(host):
                    print(
                        "[WEBSOCKET] "
                        f"{safe_url(websocket.url)}"
                    )

            page.on(
                "websocket",
                on_websocket,
            )

        # Attach to existing and future pages.
        context.on("page", attach_page)

        for existing_page in context.pages:
            attach_page(existing_page)

        if not context.pages:
            page = await context.new_page()
            attach_page(page)

        # ----------------------------------------------------
        # Open CGV
        # ----------------------------------------------------

        page = (
            context.pages[0]
            if context.pages
            else await context.new_page()
        )

        print("\n[START] Opening CGV website...")

        try:
            await page.goto(
                "https://www.cgv.vn/",
                wait_until="domcontentloaded",
                timeout=60000,
            )

        except Exception as exc:
            print(
                "[NAVIGATION WARNING] "
                f"{type(exc).__name__}: {exc}"
            )

        # ----------------------------------------------------
        # User instructions
        # ----------------------------------------------------

        print("\n" + "=" * 72)
        print("BROWSER READY")
        print("=" * 72)

        print(
            """
Perform the following actions in Chromium:

1. Log in manually if required.
2. Select a cinema.
3. Select a movie.
4. Select a showtime.
5. Wait for the booking page to load.
6. Open the seat map.
7. Wait 5-10 seconds.
8. Select and deselect one seat.
9. Return to PowerShell and press ENTER.

IMPORTANT:
- Do not share your browser profile.
- Do not share login credentials or cookies.
- The probe does not save request headers.
"""
        )

        print("=" * 72)

        await asyncio.to_thread(
            input,
            "\nPress ENTER when finished..."
        )

        # ----------------------------------------------------
        # Wait for all capture tasks
        # ----------------------------------------------------

        if response_tasks:

            print(
                "\n[WAIT] Waiting for response captures..."
            )

            await asyncio.gather(
                *response_tasks,
                return_exceptions=True,
            )

        # ----------------------------------------------------
        # Close browser
        # ----------------------------------------------------

        await context.close()

    # --------------------------------------------------------
    # Summary
    # --------------------------------------------------------

    print("\n" + "=" * 72)
    print("CAPTURE COMPLETED")
    print("=" * 72)

    print(f"Captured CGV responses: {capture_count}")
    print(f"Session directory: {session_dir.resolve()}")

    if capture_count == 0:

        print(
            "\nNo eligible CGV response bodies were captured."
        )

        print(
            "Review the [NETWORK] lines to identify "
            "the actual domains and resource types."
        )

    else:

        print(
            "\nInspect the captured files for:"
        )

        print("- Booking page HTML")
        print("- Seatmap HTML or JSON")
        print("- Seat status")
        print("- Seat identifiers")
        print("- Original ticket prices")

    print("=" * 72)


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":

    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("\n[STOP] Interrupted by user.")

    except Exception as exc:
        print(
            "\n[FATAL ERROR] "
            f"{type(exc).__name__}: {exc}"
        )

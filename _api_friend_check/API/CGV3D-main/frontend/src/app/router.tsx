/**
 * Lightweight browser History API router for the CGV3D Static 3D Seat Selection + Zalo Flow.
 *
 * Customer Journey Routes:
 * 1. `/` (or `/cinemas`) -> `{ name: "cinemas" }` (Step 1: Cinema Selection)
 * 2. `/movies` -> `{ name: "movies", cinemaId? }` (Step 2: Movie Selection)
 * 3. `/showtimes` -> `{ name: "showtimes", cinemaId?, movieId?, date? }` (Step 3: Showtime Selection)
 * 4. `/seats` (or `/viewer`) -> `{ name: "seats" }` (Step 4: 3D Cinema & Static Seat Selection)
 * 5. `/confirm` -> `{ name: "confirm" }` (Step 5 & 6: Booking Confirmation & Direct Zalo Contact)
 *
 * Engineering Sandbox Route:
 * - `/debug/viewer` -> `{ name: "placeholder-viewer" }`
 */

export type AppRoute =
  | { readonly name: "discover"; readonly movieId?: string | undefined }
  | { readonly name: "cinemas" }
  | {
      readonly name: "movies";
      readonly cinemaId?: string | null | undefined;
    }
  | {
      readonly name: "showtimes";
      readonly cinemaId?: string | null | undefined;
      readonly movieId?: string | null | undefined;
      readonly date?: string | null | undefined;
    }
  | { readonly name: "seats" }
  | { readonly name: "confirm" }
  | { readonly name: "placeholder-viewer" };

export function parseRouteFromPathname(
  pathname: string,
  search: string = "",
): AppRoute {
  const rawInput = pathname.trim();
  let cleanPath = rawInput;
  let queryPart = search;

  const qIndex = rawInput.indexOf("?");
  if (qIndex >= 0) {
    cleanPath = rawInput.slice(0, qIndex);
    if (!queryPart) {
      queryPart = rawInput.slice(qIndex);
    }
  }

  const params = new URLSearchParams(
    queryPart.startsWith("?") ? queryPart.slice(1) : queryPart,
  );

  if (cleanPath === "/explore") {
    const movieId = params.get("movieId") || undefined;
    return { name: "discover", movieId };
  }

  if (cleanPath === "/movies" || cleanPath === "/movies/") {
    const cinemaId = params.get("cinemaId")?.trim() || null;
    return {
      name: "movies",
      cinemaId,
    };
  }

  if (cleanPath === "/showtimes" || cleanPath === "/showtimes/") {
    const cinemaId = params.get("cinemaId")?.trim() || null;
    const movieId = params.get("movieId")?.trim() || null;
    const date = params.get("date")?.trim() || null;
    return {
      name: "showtimes",
      cinemaId,
      movieId,
      date,
    };
  }

  if (
    cleanPath === "/seats" ||
    cleanPath === "/seats/" ||
    cleanPath === "/viewer" ||
    cleanPath === "/viewer/"
  ) {
    return { name: "seats" };
  }

  if (cleanPath === "/confirm" || cleanPath === "/confirm/") {
    return { name: "confirm" };
  }

  if (cleanPath === "/debug/viewer" || cleanPath === "/debug/viewer/") {
    return { name: "placeholder-viewer" };
  }

  return { name: "cinemas" };
}

export function formatRouteToPathname(route: AppRoute): string {
  if (route.name === "discover") return route.movieId ? `/explore?movieId=${encodeURIComponent(route.movieId)}` : "/explore";
  if (route.name === "movies") {
    const params = new URLSearchParams();
    if (route.cinemaId && route.cinemaId.trim().length > 0) {
      params.set("cinemaId", route.cinemaId.trim());
    }
    const qs = params.toString();
    return qs ? `/movies?${qs}` : "/movies";
  }

  if (route.name === "showtimes") {
    const params = new URLSearchParams();
    if (route.cinemaId && route.cinemaId.trim().length > 0) {
      params.set("cinemaId", route.cinemaId.trim());
    }
    if (route.movieId && route.movieId.trim().length > 0) {
      params.set("movieId", route.movieId.trim());
    }
    if (route.date && route.date.trim().length > 0) {
      params.set("date", route.date.trim());
    }
    const qs = params.toString();
    return qs ? `/showtimes?${qs}` : "/showtimes";
  }

  if (route.name === "seats") {
    return "/seats";
  }

  if (route.name === "confirm") {
    return "/confirm";
  }

  if (route.name === "placeholder-viewer") {
    return "/debug/viewer";
  }

  return "/";
}

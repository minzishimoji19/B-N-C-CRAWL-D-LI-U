import React, { useCallback, useEffect, useMemo, useState } from "react";
import { AppLayout } from "../components/layout/AppLayout";
import { BookingConfirmationPage } from "../features/booking/components/BookingConfirmationPage";
import { CinemaSelectionPage } from "../features/catalog/components/CinemaSelectionPage";
import { MovieDiscoveryPage } from "../features/catalog/components/MovieDiscoveryPage";
import { MovieSelectionPage } from "../features/catalog/components/MovieSelectionPage";
import { useCatalogResources } from "../features/catalog/hooks/useCatalogResources";
import { ShowtimeSelectionPage } from "../features/showtimes/components/ShowtimeSelectionPage";
import type { ShowtimeDto } from "../features/showtimes/types/showtime.dto";
import {
  StaticSeatSelectionPage,
  type SelectedScreeningContext,
} from "../features/viewer/components/StaticSeatSelectionPage";
import { ViewerRoutePlaceholder } from "../features/viewer/components/ViewerRoutePlaceholder";
import { useViewerStore } from "../features/viewer/hooks/useViewerStore";
import {
  viewerStore,
  type ViewerStore,
} from "../features/viewer/store/viewerStore";
import type { ZaloContactConfig } from "../features/zalo/config/zaloConfig";
import type { ApiClient } from "../lib/api/apiClient";
import {
  getDefaultVietnamIsoDate,
  isValidIsoDate,
} from "../lib/utils/dateUtils";
import { AppProviders } from "./providers/AppProviders";
import {
  formatRouteToPathname,
  parseRouteFromPathname,
  type AppRoute,
} from "./router";

export interface AppProps {
  readonly initialRoute?: AppRoute | undefined;
  readonly initialScreening?: SelectedScreeningContext | null | undefined;
  readonly apiClient?: ApiClient | undefined;
  readonly store?: ViewerStore | undefined;
  readonly webglSupportedOverride?: boolean | undefined;
  readonly zaloConfigOverride?: ZaloContactConfig | undefined;
  readonly openExternalUrl?: ((url: string) => boolean) | undefined;
}

export function App({
  initialRoute,
  initialScreening = null,
  apiClient,
  store = viewerStore,
  webglSupportedOverride,
  zaloConfigOverride,
  openExternalUrl,
}: AppProps): React.JSX.Element {
  const [route, setRoute] = useState<AppRoute>(() => {
    if (initialRoute) {
      return initialRoute;
    }
    if (typeof window !== "undefined") {
      return parseRouteFromPathname(
        window.location.pathname,
        window.location.search,
      );
    }
    return { name: "cinemas" };
  });

  const [selectedCinemaId, setSelectedCinemaId] = useState<string | null>(() => {
    if (initialScreening?.cinemaId) {
      return initialScreening.cinemaId;
    }
    if (route.name === "movies" || route.name === "showtimes") {
      return route.cinemaId ?? null;
    }
    return null;
  });

  const [selectedMovieId, setSelectedMovieId] = useState<string | null>(() => {
    if (initialScreening?.movieId) {
      return initialScreening.movieId;
    }
    if (route.name === "showtimes") {
      return route.movieId ?? null;
    }
    return null;
  });

  const [selectedDate, setSelectedDate] = useState<string>(() => {
    if (initialScreening?.showDate && isValidIsoDate(initialScreening.showDate)) {
      return initialScreening.showDate;
    }
    if (route.name === "showtimes" && route.date && isValidIsoDate(route.date)) {
      return route.date;
    }
    return getDefaultVietnamIsoDate();
  });

  const [selectedShowtimeDto, setSelectedShowtimeDto] =
    useState<ShowtimeDto | null>(null);
  const [activeScreening, setActiveScreening] =
    useState<SelectedScreeningContext | null>(initialScreening);

  const selectionSummary = useViewerStore((s) => s.selectionSummary, store);

  const needsCatalog =
    route.name === "discover" ||
    route.name === "cinemas" ||
    route.name === "movies" ||
    route.name === "showtimes";

  const { cinemasState, moviesState, retryCinemas, retryMovies } =
    useCatalogResources({
      enabled: needsCatalog,
      apiClient,
    });

  const selectedCinemaObj = useMemo(() => {
    if (!selectedCinemaId || cinemasState.status !== "loaded") {
      return null;
    }
    return (
      cinemasState.items.find((c) => c.cinema_id === selectedCinemaId) ?? null
    );
  }, [cinemasState, selectedCinemaId]);

  const selectedMovieObj = useMemo(() => {
    if (!selectedMovieId || moviesState.status !== "loaded") {
      return null;
    }
    return (
      moviesState.items.find((m) => m.movie_id === selectedMovieId) ?? null
    );
  }, [moviesState, selectedMovieId]);

  // Synchronize browser history (`popstate`)
  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }
    const handlePopState = () => {
      const parsed = parseRouteFromPathname(
        window.location.pathname,
        window.location.search,
      );
      setRoute(parsed);
      if (parsed.name === "movies" && parsed.cinemaId !== undefined) {
        setSelectedCinemaId(parsed.cinemaId);
      } else if (parsed.name === "showtimes") {
        if (parsed.cinemaId !== undefined) {
          setSelectedCinemaId(parsed.cinemaId);
        }
        if (parsed.movieId !== undefined) {
          setSelectedMovieId(parsed.movieId);
        }
        if (parsed.date && isValidIsoDate(parsed.date)) {
          setSelectedDate(parsed.date);
        }
      }
    };
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const navigate = useCallback(
    (nextRoute: AppRoute, options?: { readonly replace?: boolean }) => {
      setRoute(nextRoute);
      if (typeof window !== "undefined") {
        const nextUrl = formatRouteToPathname(nextRoute);
        const currentUrl = `${window.location.pathname}${window.location.search}`;
        if (currentUrl !== nextUrl) {
          if (options?.replace) {
            window.history.replaceState(null, "", nextUrl);
          } else {
            window.history.pushState(null, "", nextUrl);
          }
        }
      }
    },
    [],
  );

  const invalidateActiveShowtime = useCallback(() => {
    setSelectedShowtimeDto(null);
    setActiveScreening(null);
    store.clearSelection();
  }, [store]);

  const handleSelectCinema = (cinemaId: string | null) => {
    if (cinemaId !== selectedCinemaId) {
      invalidateActiveShowtime();
    }
    setSelectedCinemaId(cinemaId);
  };

  const handleSelectMovie = (movieId: string | null) => {
    if (movieId !== selectedMovieId) {
      invalidateActiveShowtime();
    }
    setSelectedMovieId(movieId);
  };

  const handleChangeCinemaOnShowtimes = (cinemaId: string | null) => {
    setSelectedCinemaId(cinemaId);
    invalidateActiveShowtime();
    navigate(
      {
        name: "showtimes",
        cinemaId,
        movieId: selectedMovieId,
        date: selectedDate,
      },
      { replace: true },
    );
  };

  const handleChangeMovieOnShowtimes = (movieId: string | null) => {
    setSelectedMovieId(movieId);
    invalidateActiveShowtime();
    navigate(
      {
        name: "showtimes",
        cinemaId: selectedCinemaId,
        movieId,
        date: selectedDate,
      },
      { replace: true },
    );
  };

  const handleChangeDateOnShowtimes = (date: string) => {
    setSelectedDate(date);
    invalidateActiveShowtime();
    navigate(
      {
        name: "showtimes",
        cinemaId: selectedCinemaId,
        movieId: selectedMovieId,
        date,
      },
      { replace: true },
    );
  };

  const handleConfirmShowtime = (
    showtime: ShowtimeDto,
    resolvedDate: string,
  ) => {
    const isSameSession =
      selectedShowtimeDto !== null &&
      selectedShowtimeDto.cinema_id === showtime.cinema_id &&
      selectedShowtimeDto.session_id === showtime.session_id &&
      activeScreening?.showDate === resolvedDate;

    setSelectedShowtimeDto(showtime);
    if (showtime.cinema_id) {
      setSelectedCinemaId(showtime.cinema_id);
    }

    const cinemaName =
      showtime.cinema_name ||
      selectedCinemaObj?.cinema_name ||
      `CGV #${showtime.cinema_id}`;
    const cinemaAddress = selectedCinemaObj?.address || null;
    const movieTitle =
      showtime.movie_title ||
      selectedMovieObj?.title ||
      (selectedMovieId ? `Phim #${selectedMovieId}` : "Phim đã chọn");
    const roomName = showtime.room_name || showtime.theater || null;
    const formatName =
      showtime.format_name || showtime.cinema_type || showtime.showing_type || null;

    setActiveScreening({
      cinemaId: showtime.cinema_id,
      cinemaName,
      cinemaAddress,
      movieId: showtime.movie_id ?? selectedMovieId,
      movieTitle,
      showDate: resolvedDate,
      showTime: showtime.start_time,
      endTime: showtime.end_time || null,
      roomName,
      formatName,
    });

    // Resolve static 3D auditorium layout locally in memory — zero live seatmap/snapshot requests!
    store.configureRoomForShowtime({
      cinemaId: showtime.cinema_id,
      roomName,
      formatName,
      preserveSelection: isSameSession,
    });

    navigate({ name: "seats" });
  };

  return (
    <AppProviders>
      <AppLayout
        currentRoute={route}
        selectedCinemaId={selectedCinemaId}
        selectedMovieId={selectedMovieId}
        selectedDate={selectedDate}
        hasSelectedShowtime={activeScreening !== null}
        hasSelectedSeats={selectionSummary.selectedSeatCount > 0}
        onNavigate={navigate}
      >
        {route.name === "discover" && (
          <MovieDiscoveryPage state={moviesState} movieId={route.movieId}
            onRetry={retryMovies} onOpen={(movieId) => navigate({ name: "discover", movieId })}
            onChoose={(movieId) => { handleSelectMovie(movieId); navigate({ name: "showtimes", movieId, cinemaId: selectedCinemaId, date: selectedDate }); }} />
        )}
        {route.name === "cinemas" && (
          <CinemaSelectionPage
            cinemasState={cinemasState}
            selectedCinemaId={selectedCinemaId}
            onSelectCinema={handleSelectCinema}
            onRetryCinemas={retryCinemas}
            onContinueToMovies={() =>
              navigate({
                name: "movies",
                cinemaId: selectedCinemaId,
              })
            }
          />
        )}

        {route.name === "movies" && (
          <MovieSelectionPage
            cinemasState={cinemasState}
            moviesState={moviesState}
            selectedCinemaId={selectedCinemaId}
            selectedMovieId={selectedMovieId}
            onSelectMovie={handleSelectMovie}
            onRetryMovies={retryMovies}
            onBackToCinemas={() => navigate({ name: "cinemas" })}
            onContinueToShowtimes={() =>
              navigate({
                name: "showtimes",
                cinemaId: selectedCinemaId,
                movieId: selectedMovieId,
                date: selectedDate,
              })
            }
          />
        )}

        {route.name === "showtimes" && (
          <ShowtimeSelectionPage
            cinemasState={cinemasState}
            moviesState={moviesState}
            selectedCinemaId={selectedCinemaId}
            selectedMovieId={selectedMovieId}
            selectedDate={selectedDate}
            initialSelectedShowtime={selectedShowtimeDto}
            onChangeCinemaId={handleChangeCinemaOnShowtimes}
            onChangeMovieId={handleChangeMovieOnShowtimes}
            onChangeDate={handleChangeDateOnShowtimes}
            onConfirmShowtime={handleConfirmShowtime}
            onBackToMovies={() =>
              navigate({
                name: "movies",
                cinemaId: selectedCinemaId,
              })
            }
            apiClient={apiClient}
          />
        )}

        {route.name === "seats" && (
          <StaticSeatSelectionPage
            screening={activeScreening}
            store={store}
            webglSupportedOverride={webglSupportedOverride}
            onBackToShowtimes={() =>
              navigate({
                name: "showtimes",
                cinemaId: selectedCinemaId,
                movieId: selectedMovieId,
                date: selectedDate,
              })
            }
            onContinueToConfirm={() => navigate({ name: "confirm" })}
          />
        )}

        {route.name === "confirm" && (
          <BookingConfirmationPage
            screening={activeScreening}
            store={store}
            zaloConfigOverride={zaloConfigOverride}
            openExternalUrl={openExternalUrl}
            onBackToEditSeats={() => navigate({ name: "seats" })}
            onBackToShowtimes={() =>
              navigate({
                name: "showtimes",
                cinemaId: selectedCinemaId,
                movieId: selectedMovieId,
                date: selectedDate,
              })
            }
          />
        )}

        {route.name === "placeholder-viewer" && (
          <ViewerRoutePlaceholder
            store={store}
            webglSupportedOverride={webglSupportedOverride}
            onBackHome={() => navigate({ name: "cinemas" })}
          />
        )}
      </AppLayout>
    </AppProviders>
  );
}

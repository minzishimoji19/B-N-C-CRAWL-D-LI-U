import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { ApiClientError, type ApiClient } from "../../../lib/api/apiClient";
import {
  getDefaultVietnamIsoDate,
  isValidIsoDate,
  resolveAuthoritativeShowDate,
} from "../../../lib/utils/dateUtils";
import type {
  CatalogResourceState,
  CinemaDto,
  MovieDto,
} from "../../catalog/types/catalog.dto";
import {
  fetchShowtimesByCinema,
  fetchShowtimesByMovie,
} from "../api/showtimesApi";
import type { ShowtimeDto } from "../types/showtime.dto";

type ShowtimeQueryState =
  | { readonly status: "idle" }
  | { readonly status: "loading" }
  | {
      readonly status: "loaded";
      readonly items: readonly ShowtimeDto[];
      readonly queryDate: string;
      readonly requestId: string;
    }
  | {
      readonly status: "error";
      readonly message: string;
      readonly code: string;
      readonly requestId: string | null;
    };

export interface ShowtimeSelectionPageProps {
  readonly cinemasState: CatalogResourceState<CinemaDto>;
  readonly moviesState: CatalogResourceState<MovieDto>;
  readonly selectedCinemaId: string | null;
  readonly selectedMovieId: string | null;
  readonly selectedDate: string;
  readonly initialSelectedShowtime?: ShowtimeDto | null | undefined;
  readonly onChangeCinemaId: (cinemaId: string | null) => void;
  readonly onChangeMovieId: (movieId: string | null) => void;
  readonly onChangeDate: (date: string) => void;
  readonly onConfirmShowtime: (
    showtime: ShowtimeDto,
    resolvedDate: string,
  ) => void;
  readonly onBackToMovies: () => void;
  readonly apiClient?: ApiClient | undefined;
}

function buildUpcomingIsoDates(baseIso: string, days: number = 7): string[] {
  const anchor = isValidIsoDate(baseIso) ? baseIso : getDefaultVietnamIsoDate();
  const [yStr, mStr, dStr] = anchor.split("-");
  const baseUtc = new Date(
    Date.UTC(Number(yStr), Number(mStr) - 1, Number(dStr)),
  );
  const out: string[] = [];
  for (let i = 0; i < days; i += 1) {
    const dt = new Date(baseUtc.getTime() + i * 86_400_000);
    const yyyy = dt.getUTCFullYear();
    const mm = String(dt.getUTCMonth() + 1).padStart(2, "0");
    const dd = String(dt.getUTCDate()).padStart(2, "0");
    out.push(`${yyyy}-${mm}-${dd}`);
  }
  return out;
}

export function ShowtimeSelectionPage({
  cinemasState,
  moviesState,
  selectedCinemaId,
  selectedMovieId,
  selectedDate,
  initialSelectedShowtime,
  onChangeCinemaId,
  onChangeMovieId,
  onChangeDate,
  onConfirmShowtime,
  onBackToMovies,
  apiClient,
}: ShowtimeSelectionPageProps): React.JSX.Element {
  const [showtimesState, setShowtimesState] = useState<ShowtimeQueryState>({
    status: "idle",
  });
  const [selectedShowtime, setSelectedShowtime] = useState<ShowtimeDto | null>(
    initialSelectedShowtime ?? null,
  );
  const [reloadNonce, setReloadNonce] = useState<number>(0);

  // Monotonic sequence + AbortController prevent stale schedule responses from overwriting newer selections
  const requestSeqRef = useRef<number>(0);

  const upcomingDates = useMemo(
    () => buildUpcomingIsoDates(getDefaultVietnamIsoDate(), 7),
    [],
  );

  const selectedCinema = useMemo(() => {
    if (!selectedCinemaId || cinemasState.status !== "loaded") {
      return null;
    }
    return (
      cinemasState.items.find((c) => c.cinema_id === selectedCinemaId) ?? null
    );
  }, [cinemasState, selectedCinemaId]);

  const selectedMovie = useMemo(() => {
    if (!selectedMovieId || moviesState.status !== "loaded") {
      return null;
    }
    return (
      moviesState.items.find((m) => m.movie_id === selectedMovieId) ?? null
    );
  }, [moviesState, selectedMovieId]);

  const movieQuerySku = useMemo(() => {
    if (selectedCinemaId) {
      return null;
    }
    if (!selectedMovieId) {
      return null;
    }
    return selectedMovie?.sku ?? null;
  }, [selectedCinemaId, selectedMovieId, selectedMovie]);

  // Clear previously selected showtime whenever cinema, movie, or date changes
  const prevCriteriaRef = useRef({
    selectedCinemaId,
    selectedMovieId,
    selectedDate,
  });
  useEffect(() => {
    const prev = prevCriteriaRef.current;
    if (
      prev.selectedCinemaId !== selectedCinemaId ||
      prev.selectedMovieId !== selectedMovieId ||
      prev.selectedDate !== selectedDate
    ) {
      prevCriteriaRef.current = {
        selectedCinemaId,
        selectedMovieId,
        selectedDate,
      };
      setSelectedShowtime(null);
    }
  }, [selectedCinemaId, selectedMovieId, selectedDate]);

  // Query read-only showtimes ONLY (never calls real-time seatmap or snapshot endpoints)
  useEffect(() => {
    if (!isValidIsoDate(selectedDate)) {
      requestSeqRef.current += 1;
      setShowtimesState({
        status: "error",
        message: "Vui lòng chọn ngày chiếu hợp lệ theo định dạng YYYY-MM-DD.",
        code: "INVALID_DATE",
        requestId: null,
      });
      return;
    }

    if (!selectedCinemaId && !selectedMovieId) {
      requestSeqRef.current += 1;
      setShowtimesState({ status: "idle" });
      return;
    }

    if (!selectedCinemaId && selectedMovieId && !movieQuerySku) {
      if (moviesState.status === "loading") {
        setShowtimesState({ status: "loading" });
      } else if (moviesState.status === "error") {
        setShowtimesState({
          status: "error",
          message: "Không thể tải lịch chiếu do danh mục phim gặp lỗi.",
          code: moviesState.error.code,
          requestId: moviesState.error.requestId,
        });
      } else {
        setShowtimesState({
          status: "error",
          message: "Không tìm thấy phim đã chọn trong danh mục phim hiện hành.",
          code: "MOVIE_NOT_FOUND",
          requestId: null,
        });
      }
      return;
    }

    const seq = ++requestSeqRef.current;
    const controller = new AbortController();
    setShowtimesState({ status: "loading" });

    const runQuery = async () => {
      try {
        const res = selectedCinemaId
          ? await fetchShowtimesByCinema(selectedCinemaId, selectedDate, {
              client: apiClient,
              signal: controller.signal,
            })
          : await fetchShowtimesByMovie(movieQuerySku!, selectedDate, {
              client: apiClient,
              signal: controller.signal,
            });

        if (seq !== requestSeqRef.current || controller.signal.aborted) {
          return;
        }

        setShowtimesState({
          status: "loaded",
          items: res.data.items,
          queryDate: res.data.query_date,
          requestId: res.requestId,
        });
      } catch (err: unknown) {
        if (
          seq !== requestSeqRef.current ||
          controller.signal.aborted ||
          (err instanceof Error && err.name === "AbortError")
        ) {
          return;
        }

        if (err instanceof ApiClientError) {
          setShowtimesState({
            status: "error",
            message: err.message,
            code: err.code,
            requestId: err.requestId,
          });
        } else {
          setShowtimesState({
            status: "error",
            message:
              err instanceof Error
                ? err.message
                : "Không thể tải danh sách suất chiếu.",
            code: "UNKNOWN_ERROR",
            requestId: null,
          });
        }
      }
    };

    void runQuery();

    return () => {
      controller.abort();
    };
  }, [
    selectedCinemaId,
    selectedMovieId,
    movieQuerySku,
    moviesState,
    selectedDate,
    reloadNonce,
    apiClient,
  ]);

  const visibleShowtimes = useMemo(() => {
    if (showtimesState.status !== "loaded") {
      return [];
    }
    if (selectedCinemaId && selectedMovieId) {
      return showtimesState.items.filter((s) => {
        if (s.movie_id && s.movie_id === selectedMovieId) {
          return true;
        }
        if (
          selectedMovie &&
          s.movie_sku &&
          s.movie_sku === selectedMovie.sku
        ) {
          return true;
        }
        return false;
      });
    }
    return showtimesState.items;
  }, [showtimesState, selectedCinemaId, selectedMovieId, selectedMovie]);

  useEffect(() => {
    if (!selectedShowtime || showtimesState.status !== "loaded") {
      return;
    }
    const stillExists = visibleShowtimes.some(
      (s) =>
        s.session_id === selectedShowtime.session_id &&
        s.cinema_id === selectedShowtime.cinema_id,
    );
    if (!stillExists) {
      setSelectedShowtime(null);
    }
  }, [visibleShowtimes, selectedShowtime, showtimesState.status]);

  const handleConfirm = useCallback(() => {
    if (!selectedShowtime || !selectedShowtime.is_booking) {
      return;
    }
    const baseQueryDate =
      showtimesState.status === "loaded"
        ? showtimesState.queryDate
        : selectedDate;
    const authoritativeDate = resolveAuthoritativeShowDate(
      selectedShowtime.show_date,
      baseQueryDate,
    );
    onConfirmShowtime(selectedShowtime, authoritativeDate);
  }, [selectedShowtime, showtimesState, selectedDate, onConfirmShowtime]);

  return (
    <div className="showtimes-page-stack" data-testid="showtime-selection-page">
      <section aria-labelledby="showtimes-filter-heading" className="card selection-stepper-card">
        <div className="card-header">
          <div>
            <span className="step-kicker">Bước 3 / 6</span>
            <h2 id="showtimes-filter-heading" className="section-title">
              Chọn Ngày &amp; Suất Chiếu
            </h2>
            <p className="muted-text compact-p">
              Chọn ngày chiếu và khung giờ mong muốn để mở mô hình phòng chiếu
              3D và chọn vị trí ghế ưu tiên.
            </p>
          </div>
          <button
            type="button"
            className="secondary-btn"
            data-testid="back-to-movies-btn"
            onClick={onBackToMovies}
          >
            &larr; Quay lại chọn phim
          </button>
        </div>

        <div className="showtime-selectors-grid" style={{ marginTop: "1rem" }}>
          <div className="selector-field">
            <label htmlFor="showtime-cinema-select" className="form-label">
              Rạp chiếu
            </label>
            <select
              id="showtime-cinema-select"
              data-testid="showtime-cinema-select"
              className="select-input full-width"
              value={selectedCinemaId ?? ""}
              onChange={(e) => {
                const val = e.target.value.trim();
                onChangeCinemaId(val.length > 0 ? val : null);
              }}
            >
              <option value="">-- Tất cả rạp (lọc theo phim) --</option>
              {cinemasState.status === "loaded" &&
                cinemasState.items.map((c) => (
                  <option key={c.cinema_id} value={c.cinema_id}>
                    {c.cinema_name} {c.city ? `(${c.city})` : ""}
                  </option>
                ))}
              {selectedCinemaId &&
                (cinemasState.status !== "loaded" ||
                  !cinemasState.items.some(
                    (c) => c.cinema_id === selectedCinemaId,
                  )) && (
                  <option value={selectedCinemaId}>
                    Rạp #{selectedCinemaId}
                  </option>
                )}
            </select>
          </div>

          <div className="selector-field">
            <label htmlFor="showtime-movie-select" className="form-label">
              Phim
            </label>
            <select
              id="showtime-movie-select"
              data-testid="showtime-movie-select"
              className="select-input full-width"
              value={selectedMovieId ?? ""}
              onChange={(e) => {
                const val = e.target.value.trim();
                onChangeMovieId(val.length > 0 ? val : null);
              }}
            >
              <option value="">-- Tất cả phim tại rạp --</option>
              {moviesState.status === "loaded" &&
                moviesState.items.map((m) => (
                  <option key={m.movie_id} value={m.movie_id}>
                    {m.title}
                  </option>
                ))}
              {selectedMovieId &&
                (moviesState.status !== "loaded" ||
                  !moviesState.items.some(
                    (m) => m.movie_id === selectedMovieId,
                  )) && (
                  <option value={selectedMovieId}>
                    Phim #{selectedMovieId}
                  </option>
                )}
            </select>
          </div>

          <div className="selector-field">
            <label htmlFor="showtime-date-input" className="form-label">
              Ngày chiếu
            </label>
            <input
              id="showtime-date-input"
              data-testid="showtime-date-input"
              type="date"
              className="text-input full-width"
              value={selectedDate}
              onChange={(e) => onChangeDate(e.target.value)}
            />
          </div>
        </div>

        {/* Quick Date Pills */}
        <div
          className="date-pills-bar"
          role="group"
          aria-label="Chọn nhanh ngày chiếu"
        >
          {upcomingDates.map((iso, index) => {
            const isActive = iso === selectedDate;
            return (
              <button
                key={iso}
                type="button"
                aria-pressed={isActive}
                data-testid={`quick-date-pill-${iso}`}
                className={isActive ? "nav-btn active" : "nav-btn"}
                onClick={() => onChangeDate(iso)}
              >
                {index === 0 ? `Hôm nay (${iso})` : iso}
              </button>
            );
          })}
        </div>
      </section>

      <section aria-labelledby="showtimes-results-heading" className="card">
        <div className="card-header">
          <div>
            <h3 id="showtimes-results-heading" className="section-title">
              Các khung giờ chiếu
            </h3>
            <p className="muted-text compact-p">
              Chọn một khung giờ bên dưới để chuyển sang mô hình phòng chiếu 3D
              (không cần chờ tải trạng thái ghế trực tuyến).
            </p>
          </div>
          {showtimesState.status === "loaded" && (
            <span className="code-pill">
              {visibleShowtimes.length} suất chiếu
            </span>
          )}
        </div>

        {showtimesState.status === "idle" && (
          <div
            role="status"
            className="status-box empty-box"
            data-testid="showtimes-idle"
          >
            Vui lòng chọn rạp hoặc phim ở trên để xem danh sách suất chiếu.
          </div>
        )}

        {showtimesState.status === "loading" && (
          <div
            role="status"
            className="status-box loading-box"
            data-testid="showtimes-loading"
          >
            Đang tải lịch chiếu ngày {selectedDate}...
          </div>
        )}

        {showtimesState.status === "error" && (
          <div
            role="alert"
            className="status-box error-box"
            data-testid="showtimes-error"
          >
            <div className="error-detail-stack">
              <div>
                <strong>Không thể tải suất chiếu:</strong>{" "}
                {showtimesState.message}
              </div>
              <div className="pill-row">
                <span className="code-pill">Code: {showtimesState.code}</span>
                {showtimesState.requestId && (
                  <span className="code-pill">
                    Request ID: {showtimesState.requestId}
                  </span>
                )}
              </div>
            </div>
            <button
              type="button"
              className="secondary-btn"
              data-testid="retry-showtimes-btn"
              onClick={() => setReloadNonce((n) => n + 1)}
            >
              Thử lại
            </button>
          </div>
        )}

        {showtimesState.status === "loaded" && visibleShowtimes.length === 0 && (
          <div
            role="status"
            className="status-box empty-box"
            data-testid="showtimes-empty"
          >
            Không có suất chiếu phù hợp trong ngày {showtimesState.queryDate}.
            Vui lòng thử chọn ngày, phim hoặc rạp khác.
          </div>
        )}

        {showtimesState.status === "loaded" && visibleShowtimes.length > 0 && (
          <div
            className="showtimes-grid"
            role="list"
            data-testid="showtimes-grid"
          >
            {visibleShowtimes.map((st) => {
              const isSelected =
                selectedShowtime?.session_id === st.session_id &&
                selectedShowtime?.cinema_id === st.cinema_id;
              const displayCinemaName =
                st.cinema_name ||
                selectedCinema?.cinema_name ||
                `Rạp ${st.cinema_id}`;
              const displayMovieTitle =
                st.movie_title || selectedMovie?.title || null;
              const displayRoomLabel = st.room_name || st.theater || null;

              return (
                <div
                  key={`${st.cinema_id}-${st.session_id}`}
                  role="listitem"
                >
                  <button
                    type="button"
                    aria-pressed={isSelected}
                    disabled={!st.is_booking}
                    data-testid={`showtime-card-${st.session_id}`}
                    className={
                      isSelected
                        ? "showtime-card selected"
                        : !st.is_booking
                          ? "showtime-card disabled"
                          : "showtime-card"
                    }
                    onClick={() =>
                      setSelectedShowtime(isSelected ? null : st)
                    }
                  >
                    <div className="showtime-time-row">
                      <span className="showtime-start">{st.start_time}</span>
                      {st.end_time && (
                        <span className="muted-text showtime-end">
                          &ndash; {st.end_time}
                        </span>
                      )}
                    </div>

                    {displayMovieTitle && (
                      <div className="showtime-movie-title">
                        {displayMovieTitle}
                      </div>
                    )}

                    <div className="showtime-cinema-line muted-text">
                      {displayCinemaName}
                      {st.city ? ` (${st.city})` : ""}
                    </div>

                    <div className="pill-row">
                      {displayRoomLabel && (
                        <span className="badge-pill">
                          Phòng: {displayRoomLabel}
                        </span>
                      )}
                      {st.format_name && (
                        <span className="feature-tag">{st.format_name}</span>
                      )}
                      {st.cinema_type && st.cinema_type !== st.format_name && (
                        <span className="feature-tag">{st.cinema_type}</span>
                      )}
                      {st.showing_type && (
                        <span className="feature-tag">{st.showing_type}</span>
                      )}
                    </div>

                    {!st.is_booking && (
                      <div className="showtime-seats-line">
                        <span className="seats-closed-text">
                          Suất chiếu đã đóng
                        </span>
                      </div>
                    )}
                  </button>
                </div>
              );
            })}
          </div>
        )}

        <div className="snapshot-action-footer">
          <div className="selected-showtime-summary" aria-live="polite">
            {selectedShowtime ? (
              <span>
                <strong>Suất đã chọn:</strong> {selectedShowtime.start_time}
                {selectedShowtime.movie_title || selectedMovie?.title
                  ? ` • ${selectedShowtime.movie_title || selectedMovie?.title}`
                  : ""}
                {" • "}
                {selectedShowtime.cinema_name ||
                  selectedCinema?.cinema_name ||
                  `Rạp ${selectedShowtime.cinema_id}`}
                {selectedShowtime.room_name || selectedShowtime.theater
                  ? ` • Phòng ${selectedShowtime.room_name || selectedShowtime.theater}`
                  : ""}
              </span>
            ) : (
              <span className="muted-text">
                Chọn một suất chiếu ở trên để tiếp tục chọn ghế trong phòng
                chiếu 3D.
              </span>
            )}
          </div>

          <button
            type="button"
            className="primary-btn"
            data-testid="proceed-to-seats-btn"
            disabled={!selectedShowtime || !selectedShowtime.is_booking}
            onClick={handleConfirm}
          >
            Mở phòng chiếu 3D &amp; Chọn ghế &rarr;
          </button>
        </div>
      </section>
    </div>
  );
}

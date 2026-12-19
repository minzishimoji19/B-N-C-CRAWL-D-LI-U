import React, { useMemo, useState } from "react";
import { isValidHttpImageUrl } from "../../../lib/utils/dateUtils";
import type {
  CatalogResourceState,
  CinemaDto,
  MovieDto,
} from "../types/catalog.dto";

export interface MovieSelectionPageProps {
  readonly cinemasState: CatalogResourceState<CinemaDto>;
  readonly moviesState: CatalogResourceState<MovieDto>;
  readonly selectedCinemaId: string | null;
  readonly selectedMovieId: string | null;
  readonly onSelectMovie: (movieId: string | null) => void;
  readonly onRetryMovies: () => void;
  readonly onBackToCinemas: () => void;
  readonly onContinueToShowtimes: () => void;
}

function MoviePosterImage({
  url,
  title,
}: {
  readonly url: string | null | undefined;
  readonly title: string;
}): React.JSX.Element | null {
  const [failed, setFailed] = useState(false);

  if (failed || !isValidHttpImageUrl(url)) {
    return null;
  }

  return (
    <div className="movie-poster-frame">
      <img
        src={url.trim()}
        alt={`${title} poster`}
        className="movie-poster-img"
        loading="lazy"
        onError={() => setFailed(true)}
      />
    </div>
  );
}

export function MovieSelectionPage({
  cinemasState,
  moviesState,
  selectedCinemaId,
  selectedMovieId,
  onSelectMovie,
  onRetryMovies,
  onBackToCinemas,
  onContinueToShowtimes,
}: MovieSelectionPageProps): React.JSX.Element {
  const [movieQuery, setMovieQuery] = useState<string>("");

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

  const filteredMovies = useMemo(() => {
    if (moviesState.status !== "loaded") {
      return [];
    }
    const q = movieQuery.trim().toLowerCase();
    if (q.length === 0) {
      return moviesState.items;
    }
    return moviesState.items.filter((movie) => {
      const matchTitle = movie.title.toLowerCase().includes(q);
      const matchCat = movie.category.toLowerCase().includes(q);
      return matchTitle || matchCat;
    });
  }, [moviesState, movieQuery]);

  const canProceed = Boolean(selectedCinemaId && selectedMovieId);

  return (
    <div className="catalog-page-stack" data-testid="movie-selection-page">
      <section
        aria-labelledby="step2-movie-heading"
        className="card selection-stepper-card"
      >
        <div className="stepper-header">
          <div>
            <span className="step-kicker">Bước 2 / 6</span>
            <h2 id="step2-movie-heading" className="section-title">
              Chọn Phim Chiếu Tại Rạp
            </h2>
            <p className="muted-text compact-p">
              {selectedCinema
                ? `Rạp đang chọn: ${selectedCinema.cinema_name}${selectedCinema.address ? ` — ${selectedCinema.address}` : ""}`
                : selectedCinemaId
                  ? `Rạp đang chọn: #${selectedCinemaId}`
                  : "Vui lòng quay lại Bước 1 để chọn rạp trước khi chọn suất chiếu."}
            </p>
          </div>
          <div className="pill-row">
            <button
              type="button"
              className="secondary-btn"
              data-testid="back-to-cinemas-btn"
              onClick={onBackToCinemas}
            >
              &larr; Đổi rạp chiếu
            </button>
            <button
              type="button"
              className="primary-btn"
              data-testid="continue-to-showtimes-btn"
              disabled={!canProceed}
              onClick={onContinueToShowtimes}
            >
              Tiếp tục chọn suất chiếu &rarr;
            </button>
          </div>
        </div>

        <div className="selection-pills-row" aria-live="polite">
          <div className="selection-pill-box">
            <span className="muted-text">Rạp:</span>{" "}
            <strong data-testid="movie-step-cinema-summary">
              {selectedCinema
                ? selectedCinema.cinema_name
                : selectedCinemaId
                  ? `Rạp #${selectedCinemaId}`
                  : "Chưa chọn rạp"}
            </strong>
          </div>
          <div className="selection-pill-box">
            <span className="muted-text">Phim đã chọn:</span>{" "}
            {selectedMovie ? (
              <>
                <strong data-testid="selected-movie-summary">
                  {selectedMovie.title}
                </strong>
                <button
                  type="button"
                  className="text-link-btn"
                  onClick={() => onSelectMovie(null)}
                >
                  Bỏ chọn
                </button>
              </>
            ) : selectedMovieId ? (
              <strong data-testid="selected-movie-summary">
                Phim #{selectedMovieId}
              </strong>
            ) : (
              <span data-testid="selected-movie-summary">Chưa chọn phim</span>
            )}
          </div>
        </div>
      </section>

      <section
        aria-labelledby="movie-catalog-heading"
        className="card catalog-column"
        data-testid="movie-catalog-section"
      >
        <div className="card-header">
          <div>
            <h3 id="movie-catalog-heading" className="section-title">
              Danh sách phim đang chiếu
            </h3>
            <p className="muted-text compact-p">
              Hiển thị poster, tên phim, thể loại, thời lượng và phân loại độ
              tuổi
            </p>
          </div>
          {moviesState.status === "loaded" && (
            <span className="code-pill">
              {filteredMovies.length} / {moviesState.items.length} phim
            </span>
          )}
        </div>

        {moviesState.status === "loaded" && moviesState.items.length > 0 && (
          <div className="catalog-filter-bar">
            <label className="visually-hidden" htmlFor="movie-search-input">
              Tìm kiếm phim
            </label>
            <input
              id="movie-search-input"
              type="search"
              className="text-input compact-input"
              placeholder="Tìm tên phim hoặc thể loại..."
              value={movieQuery}
              onChange={(e) => setMovieQuery(e.target.value)}
            />
          </div>
        )}

        {moviesState.status === "loading" && (
          <div
            role="status"
            className="status-box loading-box"
            data-testid="movies-loading"
          >
            Đang tải danh sách phim...
          </div>
        )}

        {moviesState.status === "error" && (
          <div
            role="alert"
            className="status-box error-box"
            data-testid="movies-error"
          >
            <div className="error-detail-stack">
              <div>
                <strong>Không thể tải danh sách phim:</strong>{" "}
                {moviesState.error.message}
              </div>
              <div className="pill-row">
                <span className="code-pill">Code: {moviesState.error.code}</span>
                {moviesState.error.requestId && (
                  <span className="code-pill">
                    Request ID: {moviesState.error.requestId}
                  </span>
                )}
              </div>
            </div>
            <button
              type="button"
              className="secondary-btn"
              data-testid="retry-movies-btn"
              onClick={onRetryMovies}
            >
              Thử lại
            </button>
          </div>
        )}

        {moviesState.status === "loaded" && moviesState.items.length === 0 && (
          <div
            role="status"
            className="status-box empty-box"
            data-testid="movies-empty"
          >
            Hiện chưa có phim nào trong danh mục.
          </div>
        )}

        {moviesState.status === "loaded" &&
          moviesState.items.length > 0 &&
          filteredMovies.length === 0 && (
            <div role="status" className="status-box empty-box">
              Không tìm thấy phim khớp từ khóa tìm kiếm.
            </div>
          )}

        {moviesState.status === "loaded" && filteredMovies.length > 0 && (
          <div className="catalog-cards-grid" role="list">
            {filteredMovies.map((movie) => {
              const isSelected = selectedMovieId === movie.movie_id;
              return (
                <div key={movie.movie_id} role="listitem">
                  <button
                    type="button"
                    aria-pressed={isSelected}
                    data-testid={`movie-card-${movie.movie_id}`}
                    className={
                      isSelected
                        ? "catalog-item-card movie-item-card selected"
                        : "catalog-item-card movie-item-card"
                    }
                    onClick={() =>
                      onSelectMovie(isSelected ? null : movie.movie_id)
                    }
                  >
                    <MoviePosterImage url={movie.thumbnail} title={movie.title} />
                    <div className="movie-card-body">
                      <div className="catalog-item-top">
                        <strong className="catalog-item-title">
                          {movie.title}
                        </strong>
                        {movie.rating_code && (
                          <span className="badge-pill rating-badge">
                            {movie.rating_code}
                          </span>
                        )}
                      </div>
                      <div className="movie-meta-line muted-text">
                        {movie.category && <span>{movie.category}</span>}
                        {movie.duration_minutes > 0 && (
                          <span>&bull; {movie.duration_minutes} phút</span>
                        )}
                        {movie.release_date && (
                          <span>&bull; Khởi chiếu: {movie.release_date}</span>
                        )}
                      </div>
                      <div className="pill-row">
                        {movie.is_sneakshow && (
                          <span className="feature-tag sneak-tag">
                            Sneak Show
                          </span>
                        )}
                        {movie.is_new && (
                          <span className="feature-tag">Mới</span>
                        )}
                        {movie.codes &&
                          movie.codes
                            .split(",")
                            .map((c) => c.trim())
                            .filter(Boolean)
                            .map((fmt) => (
                              <span
                                key={`${movie.movie_id}-${fmt}`}
                                className="feature-tag"
                              >
                                {fmt}
                              </span>
                            ))}
                      </div>
                    </div>
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}

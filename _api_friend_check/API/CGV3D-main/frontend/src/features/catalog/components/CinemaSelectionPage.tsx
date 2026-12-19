import React, { useMemo, useState } from "react";
import { isValidHttpImageUrl } from "../../../lib/utils/dateUtils";
import type { CatalogResourceState, CinemaDto } from "../types/catalog.dto";

export interface CinemaSelectionPageProps {
  readonly cinemasState: CatalogResourceState<CinemaDto>;
  readonly selectedCinemaId: string | null;
  readonly onSelectCinema: (cinemaId: string | null) => void;
  readonly onRetryCinemas: () => void;
  readonly onContinueToMovies: () => void;
}

function resolveCinemaImageUrl(cinema: CinemaDto): string | null {
  for (const sp of cinema.specials) {
    if (isValidHttpImageUrl(sp.main_image)) {
      return sp.main_image.trim();
    }
    if (isValidHttpImageUrl(sp.small_image)) {
      return sp.small_image.trim();
    }
  }
  return null;
}

function CinemaThumbnail({
  url,
  name,
}: {
  readonly url: string | null;
  readonly name: string;
}): React.JSX.Element | null {
  const [failed, setFailed] = useState(false);
  if (!url || failed) {
    return null;
  }
  return (
    <div className="cinema-thumb-frame">
      <img
        src={url}
        alt={`${name} preview`}
        className="cinema-thumb-img"
        loading="lazy"
        onError={() => setFailed(true)}
      />
    </div>
  );
}

export function CinemaSelectionPage({
  cinemasState,
  selectedCinemaId,
  onSelectCinema,
  onRetryCinemas,
  onContinueToMovies,
}: CinemaSelectionPageProps): React.JSX.Element {
  const [cityFilter, setCityFilter] = useState<string>("ALL");
  const [cinemaQuery, setCinemaQuery] = useState<string>("");

  const availableCities = useMemo(() => {
    if (cinemasState.status !== "loaded") {
      return [];
    }
    const cities = new Set<string>();
    for (const c of cinemasState.items) {
      const trimmed = c.city?.trim();
      if (trimmed) {
        cities.add(trimmed);
      }
    }
    return Array.from(cities).sort((a, b) => a.localeCompare(b));
  }, [cinemasState]);

  const filteredCinemas = useMemo(() => {
    if (cinemasState.status !== "loaded") {
      return [];
    }
    const q = cinemaQuery.trim().toLowerCase();
    return cinemasState.items.filter((cinema) => {
      if (cityFilter !== "ALL" && cinema.city?.trim() !== cityFilter) {
        return false;
      }
      if (q.length > 0) {
        const matchName = cinema.cinema_name.toLowerCase().includes(q);
        const matchAddr = cinema.address.toLowerCase().includes(q);
        const matchCity = cinema.city.toLowerCase().includes(q);
        return matchName || matchAddr || matchCity;
      }
      return true;
    });
  }, [cinemasState, cityFilter, cinemaQuery]);

  const selectedCinema = useMemo(() => {
    if (!selectedCinemaId || cinemasState.status !== "loaded") {
      return null;
    }
    return (
      cinemasState.items.find((c) => c.cinema_id === selectedCinemaId) ?? null
    );
  }, [cinemasState, selectedCinemaId]);

  return (
    <div className="catalog-page-stack" data-testid="cinema-selection-page">
      <section
        aria-labelledby="step1-cinema-heading"
        className="card selection-stepper-card"
      >
        <div className="stepper-header">
          <div>
            <span className="step-kicker">Bước 1 / 6</span>
            <h2 id="step1-cinema-heading" className="section-title">
              Chọn Rạp Chiếu Phim
            </h2>
            <p className="muted-text compact-p">
              Lựa chọn cụm rạp bạn muốn xem phim để tiếp tục chọn phim và khung
              giờ chiếu.
            </p>
          </div>
          <button
            type="button"
            className="primary-btn"
            data-testid="continue-to-movies-btn"
            disabled={!selectedCinemaId}
            onClick={onContinueToMovies}
          >
            Tiếp tục chọn phim &rarr;
          </button>
        </div>

        <div className="selection-pills-row" aria-live="polite">
          <div className="selection-pill-box">
            <span className="muted-text">Rạp đã chọn:</span>{" "}
            {selectedCinema ? (
              <>
                <strong data-testid="selected-cinema-summary">
                  {selectedCinema.cinema_name}
                </strong>
                {selectedCinema.city && (
                  <span className="code-pill">{selectedCinema.city}</span>
                )}
                <button
                  type="button"
                  className="text-link-btn"
                  onClick={() => onSelectCinema(null)}
                >
                  Bỏ chọn
                </button>
              </>
            ) : selectedCinemaId ? (
              <strong data-testid="selected-cinema-summary">
                Rạp #{selectedCinemaId}
              </strong>
            ) : (
              <span data-testid="selected-cinema-summary">Chưa chọn rạp</span>
            )}
          </div>
        </div>
      </section>

      <section
        aria-labelledby="cinema-catalog-heading"
        className="card catalog-column"
        data-testid="cinema-catalog-section"
      >
        <div className="card-header">
          <div>
            <h3 id="cinema-catalog-heading" className="section-title">
              Danh sách cụm rạp CGV
            </h3>
            <p className="muted-text compact-p">
              Hiển thị tên rạp, địa chỉ, khu vực và định dạng phòng chiếu đặc
              biệt
            </p>
          </div>
          {cinemasState.status === "loaded" && (
            <span className="code-pill">
              {filteredCinemas.length} / {cinemasState.items.length} rạp
            </span>
          )}
        </div>

        {cinemasState.status === "loaded" && cinemasState.items.length > 0 && (
          <div className="catalog-filter-bar">
            <label className="visually-hidden" htmlFor="cinema-city-filter">
              Lọc theo tỉnh/thành phố
            </label>
            <select
              id="cinema-city-filter"
              className="select-input"
              value={cityFilter}
              onChange={(e) => setCityFilter(e.target.value)}
            >
              <option value="ALL">Tất cả tỉnh / thành phố</option>
              {availableCities.map((city) => (
                <option key={city} value={city}>
                  {city}
                </option>
              ))}
            </select>

            <label className="visually-hidden" htmlFor="cinema-search-input">
              Tìm kiếm rạp chiếu
            </label>
            <input
              id="cinema-search-input"
              type="search"
              className="text-input compact-input"
              placeholder="Tìm tên rạp, địa chỉ hoặc thành phố..."
              value={cinemaQuery}
              onChange={(e) => setCinemaQuery(e.target.value)}
            />
          </div>
        )}

        {cinemasState.status === "loading" && (
          <div
            role="status"
            className="status-box loading-box"
            data-testid="cinemas-loading"
          >
            Đang tải danh sách rạp chiếu...
          </div>
        )}

        {cinemasState.status === "error" && (
          <div
            role="alert"
            className="status-box error-box"
            data-testid="cinemas-error"
          >
            <div className="error-detail-stack">
              <div>
                <strong>Không thể tải danh sách rạp:</strong>{" "}
                {cinemasState.error.message}
              </div>
              <div className="pill-row">
                <span className="code-pill">
                  Code: {cinemasState.error.code}
                </span>
                {cinemasState.error.requestId && (
                  <span className="code-pill">
                    Request ID: {cinemasState.error.requestId}
                  </span>
                )}
              </div>
            </div>
            <button
              type="button"
              className="secondary-btn"
              data-testid="retry-cinemas-btn"
              onClick={onRetryCinemas}
            >
              Thử lại
            </button>
          </div>
        )}

        {cinemasState.status === "loaded" &&
          cinemasState.items.length === 0 && (
            <div
              role="status"
              className="status-box empty-box"
              data-testid="cinemas-empty"
            >
              Hiện chưa có dữ liệu cụm rạp từ hệ thống danh mục.
            </div>
          )}

        {cinemasState.status === "loaded" &&
          cinemasState.items.length > 0 &&
          filteredCinemas.length === 0 && (
            <div role="status" className="status-box empty-box">
              Không tìm thấy rạp phù hợp với bộ lọc hiện tại.
            </div>
          )}

        {cinemasState.status === "loaded" && filteredCinemas.length > 0 && (
          <div className="catalog-cards-grid" role="list">
            {filteredCinemas.map((cinema) => {
              const isSelected = selectedCinemaId === cinema.cinema_id;
              const imageUrl = resolveCinemaImageUrl(cinema);
              return (
                <div key={cinema.cinema_id} role="listitem">
                  <button
                    type="button"
                    aria-pressed={isSelected}
                    data-testid={`cinema-card-${cinema.cinema_id}`}
                    className={
                      isSelected
                        ? "catalog-item-card selected"
                        : "catalog-item-card"
                    }
                    onClick={() =>
                      onSelectCinema(isSelected ? null : cinema.cinema_id)
                    }
                  >
                    <CinemaThumbnail url={imageUrl} name={cinema.cinema_name} />
                    <div className="catalog-item-top">
                      <strong className="catalog-item-title">
                        {cinema.cinema_name}
                      </strong>
                      {cinema.city && (
                        <span className="badge-pill">{cinema.city}</span>
                      )}
                    </div>
                    {cinema.address && (
                      <p className="muted-text compact-p">{cinema.address}</p>
                    )}
                    <div className="pill-row">
                      {cinema.cinema_code && (
                        <span className="code-pill">
                          Mã rạp: {cinema.cinema_code}
                        </span>
                      )}
                      {cinema.specials.map((sp) => (
                        <span
                          key={`${cinema.cinema_id}-${sp.id}-${sp.code}`}
                          className="feature-tag"
                        >
                          {sp.title || sp.code}
                        </span>
                      ))}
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

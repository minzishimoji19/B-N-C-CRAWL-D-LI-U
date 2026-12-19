import React from "react";
import type { AppRoute } from "../../app/router";
import { BookingAssistanceDisclaimer } from "../common/BookingAssistanceDisclaimer";

export interface AppLayoutProps {
  readonly currentRoute: AppRoute;
  readonly selectedCinemaId?: string | null | undefined;
  readonly selectedMovieId?: string | null | undefined;
  readonly selectedDate?: string | null | undefined;
  readonly hasSelectedShowtime?: boolean | undefined;
  readonly hasSelectedSeats?: boolean | undefined;
  readonly onNavigate: (route: AppRoute) => void;
  readonly children: React.ReactNode;
}

export function AppLayout({
  currentRoute,
  selectedCinemaId,
  selectedMovieId,
  selectedDate,
  hasSelectedShowtime = false,
  hasSelectedSeats = false,
  onNavigate,
  children,
}: AppLayoutProps): React.JSX.Element {
  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="app-brand">
          <button className="brand-badge" onClick={() => onNavigate({ name: "discover" })} aria-label="CGV3D — Khám phá phim">◈ CGV3D</button>
          <span className="brand-title">EXPERIENCE YOUR CINEMA</span>
        </div>
        <nav aria-label="Điều hướng các bước đặt vé" className="app-nav">
          <button className={currentRoute.name === "discover" ? "nav-btn active" : "nav-btn"} onClick={() => onNavigate({ name: "discover" })}>Khám phá</button>
          <button
            type="button"
            className={
              currentRoute.name === "cinemas" ? "nav-btn active" : "nav-btn"
            }
            onClick={() => onNavigate({ name: "cinemas" })}
          >
            1. Chọn Rạp
          </button>

          <button
            type="button"
            className={
              currentRoute.name === "movies" ? "nav-btn active" : "nav-btn"
            }
            disabled={!selectedCinemaId && currentRoute.name !== "movies"}
            onClick={() =>
              onNavigate({
                name: "movies",
                cinemaId: selectedCinemaId,
              })
            }
          >
            2. Chọn Phim
          </button>

          <button
            type="button"
            className={
              currentRoute.name === "showtimes" ? "nav-btn active" : "nav-btn"
            }
            disabled={
              !selectedCinemaId &&
              !selectedMovieId &&
              currentRoute.name !== "showtimes"
            }
            onClick={() =>
              onNavigate({
                name: "showtimes",
                cinemaId: selectedCinemaId,
                movieId: selectedMovieId,
                date: selectedDate,
              })
            }
          >
            3. Suất Chiếu
          </button>

          <button
            type="button"
            className={
              currentRoute.name === "seats" ? "nav-btn active" : "nav-btn"
            }
            disabled={!hasSelectedShowtime && currentRoute.name !== "seats"}
            onClick={() => onNavigate({ name: "seats" })}
          >
            4. Chọn Ghế 3D
          </button>

          <button
            type="button"
            className={
              currentRoute.name === "confirm" ? "nav-btn active" : "nav-btn"
            }
            disabled={
              (!hasSelectedShowtime || !hasSelectedSeats) &&
              currentRoute.name !== "confirm"
            }
            onClick={() => onNavigate({ name: "confirm" })}
          >
            5. Xác Nhận &amp; Zalo
          </button>
        </nav>
      </header>
      <BookingAssistanceDisclaimer />
      <main className="app-main">{children}</main>
      <footer className="site-footer"><strong>◈ CGV3D</strong><p>Trải nghiệm phòng chiếu trước khi chọn ghế.</p><span>Nền tảng hỗ trợ độc lập · Không giữ chỗ · Không thanh toán trực tuyến</span></footer>
    </div>
  );
}

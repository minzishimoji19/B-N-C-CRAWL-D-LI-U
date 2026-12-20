import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Film, MapPin } from 'lucide-react';
import Header from './components/Header';
import HeroSection from './components/HeroSection';
import StepProgress from './components/StepProgress';
import StepCinema from './components/StepCinema';
import StepMovie from './components/StepMovie';
import StepShowtime from './components/StepShowtime';
import StepSeat3D from './components/StepSeat3D';
import StepConfirmZalo from './components/StepConfirmZalo';
import Footer from './components/Footer';
import ApiStatusBadge from './components/ApiStatusBadge';
import {
  CINEMAS,
  MOVIES,
  getCinemasForMovie,
  getMoviesForCinema,
} from './data/cgvNationwideData';
import {
  checkBackendHealth,
  clearApiCache,
  extractFormatTagsFromShowtimes,
  fetchCinemas,
  fetchMovies,
  fetchSeatMap,
  fetchShowtimesByCinema,
  fetchShowtimesByMovie,
  getApiStatus,
  normalizeCinemaId,
  subscribeApiStatus,
} from './services/cinemaApi';

function getOffsetDateKey(offsetDays = 0) {
  const d = new Date();
  const target = new Date(d.getFullYear(), d.getMonth(), d.getDate() + offsetDays);
  const y = target.getFullYear();
  const m = String(target.getMonth() + 1).padStart(2, '0');
  const day = String(target.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function getTodayKey() {
  return getOffsetDateKey(0);
}

const LANGUAGE_TAG_ORDER = [
  '2D Phụ đề Việt',
  '2D Phụ đề Anh',
  '2D Lồng tiếng',
  '2D Thuyết minh',
  '2D Phụ đề Việt & Anh',
  '2D Lồng tiếng • Phụ đề Anh',
];

export default function App() {
  const bookingSectionRef = useRef(null);

  const [moviesCatalog, setMoviesCatalog] = useState(MOVIES);
  const [cinemasCatalog, setCinemasCatalog] = useState(CINEMAS);

  const [bookingMode, setBookingMode] = useState('by_movie'); // 'by_movie' | 'by_cinema'
  const [currentStep, setCurrentStep] = useState(1);
  const [maxReachedStep, setMaxReachedStep] = useState(1);

  const [selectedCinema, setSelectedCinema] = useState(null);
  const [selectedMovie, setSelectedMovie] = useState(null);
  const [selectedDate, setSelectedDate] = useState('');
  const [selectedShowtime, setSelectedShowtime] = useState(null);

  const [seatLayout, setSeatLayout] = useState(null);
  const [isLoadingSeatMap, setIsLoadingSeatMap] = useState(false);

  const [viewMode, setViewMode] = useState('overview');
  const [selectedSeats, setSelectedSeats] = useState([]);
  const [povSeat, setPovSeat] = useState(null);
  const [comboQuantities, setComboQuantities] = useState({});
  const [note, setNote] = useState('');

  const [showtimeCountsByCinema, setShowtimeCountsByCinema] = useState(null);
  const [formatTagsByCinema, setFormatTagsByCinema] = useState(null);
  const [liveCinemaIdsForMovie, setLiveCinemaIdsForMovie] = useState(null);
  const [liveMovieKeysForCinema, setLiveMovieKeysForCinema] = useState(null);
  const [apiStatus, setApiStatus] = useState(() => getApiStatus());
  const [isRetryingApi, setIsRetryingApi] = useState(false);
  const [apiRefreshNonce, setApiRefreshNonce] = useState(0);

  const loadCatalogFromApi = async (isManualRetry = false) => {
    if (isManualRetry) {
      clearApiCache();
      setIsRetryingApi(true);
      await checkBackendHealth();
    }
    try {
      const [moviesRes, cinemasRes] = await Promise.allSettled([
        fetchMovies(),
        fetchCinemas(),
      ]);
      if (moviesRes.status === 'fulfilled' && Array.isArray(moviesRes.value) && moviesRes.value.length > 0) {
        setMoviesCatalog(moviesRes.value);
      }
      if (cinemasRes.status === 'fulfilled' && Array.isArray(cinemasRes.value) && cinemasRes.value.length > 0) {
        setCinemasCatalog(cinemasRes.value);
      }
    } finally {
      if (isManualRetry) {
        setIsRetryingApi(false);
        setApiRefreshNonce((n) => n + 1);
      }
    }
  };

  useEffect(() => {
    const unsubscribe = subscribeApiStatus(setApiStatus);
    loadCatalogFromApi(false);
    return unsubscribe;
  }, []);

  // Khi đang ở luồng Đặt theo Phim và đã chọn phim -> gọi suất chiếu thật để đếm độ hot rạp + tổng hợp tag 2D + lọc rạp
  useEffect(() => {
    let cancelled = false;
    if (bookingMode !== 'by_movie' || !selectedMovie) {
      setShowtimeCountsByCinema(null);
      setFormatTagsByCinema(null);
      setLiveCinemaIdsForMovie(null);
      return undefined;
    }

    const movieKey = selectedMovie.sku || selectedMovie.id;
    const queryDate = selectedDate || getTodayKey();

    const loadMovieShowtimes = async () => {
      let items = await fetchShowtimesByMovie(movieKey, queryDate);
      if ((!items || items.length === 0) && !selectedDate) {
        items = await fetchShowtimesByMovie(movieKey, getOffsetDateKey(1));
      }
      if (cancelled) return;

      const counts = new Map();
      const groupedByCinema = new Map();

      (items || []).forEach((s) => {
        const cid = normalizeCinemaId(s.cinemaId);
        if (!cid) return;
        counts.set(cid, (counts.get(cid) || 0) + 1);
        if (!groupedByCinema.has(cid)) groupedByCinema.set(cid, []);
        groupedByCinema.get(cid).push(s);
      });

      const sortedTags = new Map();
      groupedByCinema.forEach((cinemaItems, cid) => {
        sortedTags.set(cid, extractFormatTagsFromShowtimes(cinemaItems));
      });

      setShowtimeCountsByCinema(counts);
      setFormatTagsByCinema(sortedTags);
      setLiveCinemaIdsForMovie(counts.size > 0 ? new Set(counts.keys()) : null);
    };

    loadMovieShowtimes().catch(() => {
      if (!cancelled) {
        setShowtimeCountsByCinema(null);
        setFormatTagsByCinema(null);
        setLiveCinemaIdsForMovie(null);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [bookingMode, selectedMovie, selectedDate, apiRefreshNonce]);

  // Khi đang ở luồng Đặt theo Rạp và đã chọn rạp -> gọi suất chiếu thật để lọc phim đang chiếu tại rạp
  useEffect(() => {
    let cancelled = false;
    if (bookingMode !== 'by_cinema' || !selectedCinema) {
      setLiveMovieKeysForCinema(null);
      return undefined;
    }

    const queryDate = selectedDate || getTodayKey();
    const loadCinemaShowtimes = async () => {
      let items = await fetchShowtimesByCinema(selectedCinema.id, queryDate);
      if ((!items || items.length === 0) && !selectedDate) {
        items = await fetchShowtimesByCinema(selectedCinema.id, getOffsetDateKey(1));
      }
      if (cancelled) return;

      const keys = new Set();
      (items || []).forEach((s) => {
        if (s.movieId) keys.add(String(s.movieId));
        if (s.movieSku) keys.add(String(s.movieSku));
      });

      setLiveMovieKeysForCinema(keys.size > 0 ? keys : null);
    };

    loadCinemaShowtimes().catch(() => {
      if (!cancelled) {
        setLiveMovieKeysForCinema(null);
      }
    });

    return () => {
      cancelled = true;
    };
  }, [bookingMode, selectedCinema, selectedDate, apiRefreshNonce]);

  // Lọc chéo 2 chiều Phim <-> Rạp
  const availableMovies = useMemo(() => {
    if (bookingMode === 'by_cinema' && selectedCinema) {
      if (liveMovieKeysForCinema) {
        const filtered = moviesCatalog.filter(
          (m) =>
            liveMovieKeysForCinema.has(String(m.id)) ||
            (m.sku && liveMovieKeysForCinema.has(String(m.sku)))
        );
        if (filtered.length > 0) return filtered;
      }
      if (selectedCinema._source !== 'live') {
        return getMoviesForCinema(selectedCinema.id);
      }
    }
    return moviesCatalog;
  }, [bookingMode, selectedCinema, moviesCatalog, liveMovieKeysForCinema]);

  const availableCinemas = useMemo(() => {
    if (bookingMode === 'by_movie' && selectedMovie) {
      if (liveCinemaIdsForMovie) {
        const filtered = cinemasCatalog.filter((c) =>
          liveCinemaIdsForMovie.has(normalizeCinemaId(c.id))
        );
        if (filtered.length > 0) return filtered;
      }
      if (selectedMovie._source !== 'live') {
        return getCinemasForMovie(selectedMovie.id);
      }
    }
    return cinemasCatalog;
  }, [bookingMode, selectedMovie, cinemasCatalog, liveCinemaIdsForMovie]);

  const scrollToBooking = () => {
    bookingSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const resetFromStep = (targetStep) => {
    if (targetStep <= 4) {
      setComboQuantities({});
      setNote('');
    }
    if (targetStep <= 3) {
      setSeatLayout(null);
      setSelectedSeats([]);
      setPovSeat(null);
      setViewMode('overview');
    }
    if (targetStep <= 2) {
      setSelectedDate('');
      setSelectedShowtime(null);
      if (bookingMode === 'by_movie') {
        setSelectedCinema(null);
      } else {
        setSelectedMovie(null);
      }
    }
    if (targetStep <= 1) {
      setSelectedMovie(null);
      setSelectedCinema(null);
      setShowtimeCountsByCinema(null);
      setFormatTagsByCinema(null);
      setLiveCinemaIdsForMovie(null);
      setLiveMovieKeysForCinema(null);
    }
  };

  const goToStep = (nextStep) => {
    if (nextStep < currentStep) {
      resetFromStep(nextStep);
      setMaxReachedStep(nextStep);
    } else {
      setMaxReachedStep((prev) => Math.max(prev, nextStep));
    }
    setCurrentStep(nextStep);
    setTimeout(() => {
      bookingSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 40);
  };

  const handleChangeBookingMode = (nextMode) => {
    if (nextMode === bookingMode) return;
    setBookingMode(nextMode);
    setCurrentStep(1);
    setMaxReachedStep(1);
    setSelectedMovie(null);
    setSelectedCinema(null);
    setSelectedDate('');
    setSelectedShowtime(null);
    setSeatLayout(null);
    setSelectedSeats([]);
    setPovSeat(null);
    setViewMode('overview');
    setComboQuantities({});
    setNote('');
    setShowtimeCountsByCinema(null);
    setFormatTagsByCinema(null);
    setLiveCinemaIdsForMovie(null);
    setLiveMovieKeysForCinema(null);
  };

  const loadSeatMapForShowtime = async (showtimeId, roomContext = {}) => {
    if (!showtimeId) return;
    setIsLoadingSeatMap(true);
    try {
      const data = await fetchSeatMap(showtimeId, roomContext);
      setSeatLayout(data);
      // Nếu ghế đang chọn không còn trống sau khi làm mới -> lọc bỏ
      setSelectedSeats((prev) =>
        prev.filter((sel) => {
          const fresh = data.seats.find((s) => s.id === sel.id);
          return fresh && fresh.status === 'available';
        })
      );
    } finally {
      setIsLoadingSeatMap(false);
    }
  };

  const handleSelectMovie = (movie) => {
    setSelectedMovie(movie);
    setSelectedDate('');
    setSelectedShowtime(null);
    setSeatLayout(null);
    setSelectedSeats([]);
    setPovSeat(null);
    setViewMode('overview');
    setComboQuantities({});
    setNote('');
    if (bookingMode === 'by_movie') {
      setSelectedCinema(null);
      setMaxReachedStep(2);
      setCurrentStep(2);
    } else {
      setMaxReachedStep(3);
      setCurrentStep(3);
    }
    setTimeout(() => {
      bookingSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 40);
  };

  const handleSelectCinema = (cinema) => {
    setSelectedCinema(cinema);
    setSelectedDate('');
    setSelectedShowtime(null);
    setSeatLayout(null);
    setSelectedSeats([]);
    setPovSeat(null);
    setViewMode('overview');
    setComboQuantities({});
    setNote('');
    if (bookingMode === 'by_cinema') {
      setSelectedMovie(null);
      setMaxReachedStep(2);
      setCurrentStep(2);
    } else {
      setMaxReachedStep(3);
      setCurrentStep(3);
    }
    setTimeout(() => {
      bookingSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 40);
  };

  const handleSelectShowtime = (showtimeObj) => {
    setSelectedShowtime(showtimeObj);
    setSelectedSeats([]);
    setPovSeat(null);
    setViewMode('overview');
    loadSeatMapForShowtime(showtimeObj?.id, {
      cinemaId: showtimeObj?.cinemaId || activeCinema?.id,
      cinemaName: showtimeObj?.cinemaName || activeCinema?.name,
      roomName: showtimeObj?.roomName,
      showDate: selectedDate,
    });
    goToStep(4);
  };

  const handleToggleSeat = (seat) => {
    setSelectedSeats((prev) => {
      const exists = prev.some((s) => s.id === seat.id);
      if (exists) {
        return prev.filter((s) => s.id !== seat.id);
      }
      return [...prev, seat];
    });
  };

  const handleSelectSeatForPov = (seat) => {
    setSelectedSeats((prev) =>
      prev.some((s) => s.id === seat.id) ? prev : [...prev, seat]
    );
    setPovSeat(seat);
    setViewMode('pov');
  };

  const handleRemoveSeat = (seatId) => {
    setSelectedSeats((prev) => prev.filter((s) => s.id !== seatId));
    if (povSeat?.id === seatId) {
      setPovSeat(null);
      setViewMode('overview');
    }
  };

  const handleChangeComboQty = (comboId, qty) => {
    setComboQuantities((prev) => ({
      ...prev,
      [comboId]: qty,
    }));
  };

  const activeMovie = selectedMovie || availableMovies[0] || MOVIES[0];
  const activeCinema = selectedCinema || availableCinemas[0] || CINEMAS[0];

  const isCurrentStepReady =
    currentStep === 1
      ? bookingMode === 'by_movie'
        ? Boolean(selectedMovie)
        : Boolean(selectedCinema)
      : currentStep === 2
        ? Boolean(selectedMovie && selectedCinema)
        : currentStep === 3
          ? Boolean(selectedShowtime)
          : selectedSeats.length > 0;

  const nextStepLabel =
    currentStep === 1
      ? bookingMode === 'by_movie'
        ? 'Tiếp tục: Chọn Rạp'
        : 'Tiếp tục: Chọn Phim'
      : currentStep === 2
        ? 'Tiếp tục: Chọn Suất chiếu'
        : currentStep === 3
          ? 'Tiếp tục: Xem ghế 3D'
          : 'Xem xác nhận & Chốt Zalo';

  return (
    <div className="min-h-screen bg-cinema-bg text-white">
      {/* Nền & ánh sáng đỏ trầm liền mạch từ mép trên Header qua Hero */}
      <div
        id="top"
        className="relative overflow-hidden bg-gradient-to-b from-[#170910] via-cinema-bg to-cinema-bg"
      >
        <div className="pointer-events-none absolute -top-16 left-1/2 z-0 h-72 w-[560px] -translate-x-1/2 rounded-full bg-cgv-red/20 blur-[120px]" />
        <Header />
        <HeroSection onStartBooking={scrollToBooking} />
      </div>

      <main>
        {/* Luồng đặt vé 5 bước (2 chế độ: Đặt theo Phim / Đặt theo Rạp) */}
        <section
          id="booking-flow"
          ref={bookingSectionRef}
          className="mx-auto max-w-5xl px-4 pb-28 pt-4 sm:px-6 sm:pb-16 sm:pt-6"
        >
          {/* Cụm chuyển chế độ đặt vé (2 nút bằng nhau, đặt trên thanh Stepper) */}
          <div className="mb-4 flex justify-center">
            <div className="grid w-full max-w-sm grid-cols-2 gap-1 rounded-full border border-white/10 bg-cinema-surface p-1">
              <button
                type="button"
                aria-pressed={bookingMode === 'by_movie'}
                onClick={() => handleChangeBookingMode('by_movie')}
                className={`inline-flex w-full items-center justify-center gap-1.5 rounded-full px-4 py-2 text-xs font-extrabold transition active:scale-95 sm:text-sm ${
                  bookingMode === 'by_movie'
                    ? 'bg-gradient-to-r from-cgv-red to-rose-600 text-white shadow-md shadow-cgv-red/25 ring-1 ring-cgv-gold/50'
                    : 'text-zinc-300 hover:bg-white/5 hover:text-white'
                }`}
              >
                <Film className="h-3.5 w-3.5 text-cgv-gold" />
                <span>Đặt theo Phim</span>
              </button>

              <button
                type="button"
                aria-pressed={bookingMode === 'by_cinema'}
                onClick={() => handleChangeBookingMode('by_cinema')}
                className={`inline-flex w-full items-center justify-center gap-1.5 rounded-full px-4 py-2 text-xs font-extrabold transition active:scale-95 sm:text-sm ${
                  bookingMode === 'by_cinema'
                    ? 'bg-gradient-to-r from-cgv-red to-rose-600 text-white shadow-md shadow-cgv-red/25 ring-1 ring-cgv-gold/50'
                    : 'text-zinc-300 hover:bg-white/5 hover:text-white'
                }`}
              >
                <MapPin className="h-3.5 w-3.5 text-cgv-gold" />
                <span>Đặt theo Rạp</span>
              </button>
            </div>
          </div>

          <StepProgress
            bookingMode={bookingMode}
            currentStep={currentStep}
            maxReachedStep={maxReachedStep}
            onStepClick={goToStep}
          />

          {/* Trạng thái nguồn dữ liệu API ở Bước 1 & Bước 2 */}
          {currentStep <= 2 && (
            <div className="mb-4">
              <ApiStatusBadge
                apiStatus={apiStatus}
                isRetrying={isRetryingApi}
                onRetry={() => loadCatalogFromApi(true)}
              />
            </div>
          )}

          {/* Bước 1 */}
          {currentStep === 1 && bookingMode === 'by_movie' && (
            <StepMovie
              movies={moviesCatalog}
              selectedMovie={selectedMovie}
              onSelectMovie={handleSelectMovie}
              stepNumber={1}
            />
          )}
          {currentStep === 1 && bookingMode === 'by_cinema' && (
            <StepCinema
              cinemas={cinemasCatalog}
              selectedCinema={selectedCinema}
              onSelectCinema={handleSelectCinema}
              stepNumber={1}
            />
          )}

          {/* Bước 2 */}
          {currentStep === 2 && bookingMode === 'by_movie' && (
            <StepCinema
              cinemas={availableCinemas}
              selectedCinema={selectedCinema}
              onSelectCinema={handleSelectCinema}
              stepNumber={2}
              selectedMovie={selectedMovie}
              showtimeCountsByCinema={showtimeCountsByCinema}
              formatTagsByCinema={formatTagsByCinema}
            />
          )}
          {currentStep === 2 && bookingMode === 'by_cinema' && (
            <StepMovie
              movies={availableMovies}
              selectedMovie={selectedMovie}
              onSelectMovie={handleSelectMovie}
              stepNumber={2}
            />
          )}

          {/* Bước 3: Suất chiếu */}
          {currentStep === 3 && (
            <StepShowtime
              movie={activeMovie}
              cinema={activeCinema}
              selectedDate={selectedDate}
              onSelectDate={(d) => {
                setSelectedDate(d);
                setSelectedShowtime(null);
              }}
              selectedShowtime={selectedShowtime}
              onSelectShowtime={handleSelectShowtime}
              apiStatus={apiStatus}
              isRetryingApi={isRetryingApi}
              onRetryApi={() => loadCatalogFromApi(true)}
              apiRefreshNonce={apiRefreshNonce}
            />
          )}

          {/* Bước 4: Xem ghế 3D Standard */}
          {currentStep === 4 && (
            <StepSeat3D
              movie={activeMovie}
              cinema={activeCinema}
              selectedDate={selectedDate}
              showtime={selectedShowtime}
              seatLayout={seatLayout}
              isLoadingSeatMap={isLoadingSeatMap}
              onRefreshSeatMap={() =>
                loadSeatMapForShowtime(selectedShowtime?.id, {
                  cinemaId: selectedShowtime?.cinemaId || activeCinema?.id,
                  cinemaName: selectedShowtime?.cinemaName || activeCinema?.name,
                  roomName: selectedShowtime?.roomName,
                })
              }
              viewMode={viewMode}
              selectedSeats={selectedSeats}
              povSeat={povSeat}
              onToggleSeat={handleToggleSeat}
              onSelectSeatForPov={handleSelectSeatForPov}
              onRemoveSeat={handleRemoveSeat}
              onBackToOverview={() => setViewMode('overview')}
              onProceed={() => goToStep(5)}
            />
          )}

          {/* Bước 5: Xác nhận & Chốt Zalo */}
          {currentStep === 5 && (
            <StepConfirmZalo
              cinema={activeCinema}
              movie={activeMovie}
              selectedDate={selectedDate}
              showtime={selectedShowtime}
              selectedSeats={selectedSeats}
              comboQuantities={comboQuantities}
              onChangeComboQty={handleChangeComboQty}
              note={note}
              onChangeNote={setNote}
              onBackToSeats={() => goToStep(4)}
            />
          )}

          {/* Thanh điều hướng dưới cùng trên Desktop (Bước 1–3) */}
          {currentStep < 4 && (
            <div className="mt-8 hidden items-center justify-between border-t border-white/10 pt-5 sm:flex">
              <button
                type="button"
                disabled={currentStep === 1}
                onClick={() => goToStep(currentStep - 1)}
                className={`inline-flex items-center gap-1.5 rounded-xl border px-4 py-3 text-sm font-bold transition ${
                  currentStep === 1
                    ? 'cursor-not-allowed border-white/5 text-zinc-600'
                    : 'border-white/15 bg-cinema-surface text-zinc-200 hover:border-white/30'
                }`}
              >
                <ChevronLeft className="h-4 w-4" />
                <span>Quay lại</span>
              </button>

              <button
                type="button"
                disabled={!isCurrentStepReady}
                onClick={() => isCurrentStepReady && goToStep(currentStep + 1)}
                className={`inline-flex items-center gap-2 rounded-xl px-6 py-3 text-sm font-extrabold text-white transition ${
                  isCurrentStepReady
                    ? 'bg-gradient-to-r from-cgv-red to-rose-600 shadow-lg shadow-cgv-red/30 hover:brightness-110 active:scale-95'
                    : 'cursor-not-allowed bg-white/10 text-zinc-500'
                }`}
              >
                <span>{nextStepLabel}</span>
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>
          )}
        </section>
      </main>

      <Footer />

      {/* Thanh Sticky dưới đáy màn hình cho Mobile (Bước 1–3) */}
      {currentStep < 4 && (
        <div className="fixed inset-x-0 bottom-0 z-40 border-t border-white/10 bg-cinema-bg/95 px-4 py-3 backdrop-blur-lg sm:hidden">
          <div className="mx-auto flex max-w-5xl items-center gap-2.5">
            {currentStep > 1 && (
              <button
                type="button"
                aria-label="Quay lại bước trước"
                onClick={() => goToStep(currentStep - 1)}
                className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border border-white/15 bg-cinema-surface text-zinc-200 active:scale-95"
              >
                <ChevronLeft className="h-5 w-5" />
              </button>
            )}
            <button
              type="button"
              disabled={!isCurrentStepReady}
              onClick={() => isCurrentStepReady && goToStep(currentStep + 1)}
              className={`flex h-12 flex-1 items-center justify-center gap-2 rounded-xl px-4 text-sm font-extrabold text-white ${
                isCurrentStepReady
                  ? 'bg-gradient-to-r from-cgv-red to-rose-600 shadow-lg shadow-cgv-red/30 active:scale-[0.98]'
                  : 'cursor-not-allowed bg-white/10 text-zinc-500'
              }`}
            >
              <span>{nextStepLabel}</span>
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

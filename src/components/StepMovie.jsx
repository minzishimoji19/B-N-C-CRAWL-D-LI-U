import React, { useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Clock, Film, Search, Sparkles, X } from 'lucide-react';
import { normalizeVietnamese } from '../data/cgvNationwideData';

const AGE_BADGE_STYLES = {
  T18: 'bg-red-600 text-white',
  T16: 'bg-orange-500 text-black',
  T13: 'bg-amber-400 text-black',
  P: 'bg-emerald-500 text-black',
};

function MoviePosterImage({ movie }) {
  const fallbackSrc = movie.fallbackPoster || '/posters/movie-1.svg';
  const sources = useMemo(() => {
    const rawList = [
      ...(Array.isArray(movie.posterCandidates) ? movie.posterCandidates : []),
      movie.poster,
      movie.thumbnail,
      fallbackSrc,
    ];
    return [...new Set(rawList.filter(Boolean))];
  }, [movie.posterCandidates, movie.poster, movie.thumbnail, fallbackSrc]);

  const [attemptIdx, setAttemptIdx] = useState(0);

  useEffect(() => {
    setAttemptIdx(0);
  }, [movie.id, movie.poster]);

  if (attemptIdx >= sources.length) {
    return (
      <div className="flex h-full w-full flex-col items-center justify-center bg-gradient-to-br from-zinc-900 via-[#1b1218] to-black p-4 text-center">
        <Film className="mb-2 h-8 w-8 text-amber-400/80" />
        <p className="line-clamp-3 text-xs font-extrabold text-white">{movie.title}</p>
        <span className="mt-1.5 rounded bg-white/10 px-2 py-0.5 text-[10px] font-semibold text-zinc-300">
          {movie.ageRating || '2D'}
        </span>
      </div>
    );
  }

  return (
    <img
      src={sources[attemptIdx]}
      alt={movie.title}
      loading="lazy"
      decoding="async"
      referrerPolicy="no-referrer"
      onError={() => setAttemptIdx((i) => i + 1)}
      className="h-full w-full object-cover transition duration-300 group-hover:scale-105"
    />
  );
}

export default function StepMovie({
  movies,
  selectedMovie,
  onSelectMovie,
}) {
  const [query, setQuery] = useState('');

  const filteredMovies = useMemo(() => {
    const q = normalizeVietnamese(query);
    if (!q) return movies;
    return movies.filter(
      (m) =>
        normalizeVietnamese(m.title).includes(q) ||
        normalizeVietnamese(m.genre).includes(q)
    );
  }, [movies, query]);

  return (
    <div className="animate-step-in space-y-4">
      {/* Ô tìm nhanh tên phim không dấu */}
      <div className="flex justify-end">
        <div className="relative w-full sm:w-72">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-500" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Tìm tên phim..."
            className="w-full rounded-xl border border-white/15 bg-cinema-surface py-2 pl-9 pr-8 text-xs text-white placeholder-zinc-500 outline-none transition focus:border-cgv-gold"
          />
          {query && (
            <button
              type="button"
              aria-label="Xóa tìm kiếm phim"
              onClick={() => setQuery('')}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-400 hover:text-white"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {filteredMovies.length === 0 ? (
        <div className="rounded-2xl border border-white/10 bg-cinema-surface p-8 text-center text-sm text-zinc-400">
          Không tìm thấy phim phù hợp với từ khóa &ldquo;{query}&rdquo;.
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
          {filteredMovies.map((movie) => {
            const isSelected = selectedMovie?.id === movie.id;
            const ageStyle = AGE_BADGE_STYLES[movie.ageRating] || 'bg-zinc-600 text-white';

            return (
              <button
                key={movie.id}
                type="button"
                onClick={() => onSelectMovie(movie)}
                className={`group flex flex-col overflow-hidden rounded-2xl border text-left transition active:scale-[0.98] ${
                  isSelected
                    ? 'border-cgv-gold bg-cinema-surface shadow-xl shadow-cgv-gold/15 ring-1 ring-cgv-gold/60'
                    : 'border-white/10 bg-cinema-surface hover:border-white/25'
                }`}
              >
                {/* Poster */}
                <div className="relative aspect-[2/3] w-full overflow-hidden bg-black">
                  <MoviePosterImage movie={movie} />
                  <div className="absolute inset-x-0 top-0 flex items-start justify-between gap-1 p-2 sm:p-2.5">
                    <span className={`rounded-md px-2 py-0.5 text-[11px] font-extrabold ${ageStyle}`}>
                      {movie.ageRating}
                    </span>
                    <div className="flex flex-col items-end gap-1">
                      {movie.isSneakShow && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-400/95 px-2 py-0.5 text-[10px] font-extrabold text-black shadow">
                          <Sparkles className="h-2.5 w-2.5" />
                          Chiếu sớm
                        </span>
                      )}
                    </div>
                  </div>

                  {isSelected && (
                    <div className="absolute bottom-2.5 right-2.5 flex items-center gap-1 rounded-full bg-cgv-gold px-2.5 py-1 text-[11px] font-extrabold text-black shadow-lg">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      <span>Đã chọn</span>
                    </div>
                  )}
                </div>

                {/* Thông tin phim */}
                <div className="flex flex-1 flex-col justify-between p-3">
                  <div>
                    <h3 className="line-clamp-2 text-sm font-bold text-white">
                      {movie.title}
                    </h3>
                    <p className="mt-1 line-clamp-1 text-[11px] text-zinc-400">
                      {/^now\s*showing$/i.test(String(movie.genre || '').trim())
                        ? 'Đang chiếu'
                        : /^coming\s*soon$/i.test(String(movie.genre || '').trim())
                          ? 'Sắp chiếu'
                          : movie.genre}
                    </p>
                  </div>

                  <div className="mt-3 flex items-center justify-between gap-1.5 border-t border-white/10 pt-2.5">
                    <span className="inline-flex items-center gap-1 text-[11px] text-zinc-300">
                      <Clock className="h-3 w-3 text-zinc-500" />
                      {movie.duration}
                    </span>
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

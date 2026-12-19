import { useState } from "react";
import type { CatalogResourceState, MovieDto } from "../types/catalog.dto";

function safeMedia(value: string | null): string | undefined {
  if (!value) return undefined;
  try { const url = new URL(value); return url.protocol === "https:" ? url.href : undefined; } catch { return undefined; }
}

export function MovieDiscoveryPage({ state, movieId, onRetry, onOpen, onChoose }: {
  state: CatalogResourceState<MovieDto>; movieId?: string | undefined;
  onRetry: () => void; onOpen: (id?: string) => void; onChoose: (id: string) => void;
}) {
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  if (state.status === "loading") return <section className="discovery-skeleton" role="status" aria-label="Đang tải phim"><div /><div /><div /></section>;
  if (state.status === "error") return <section className="card error-box" role="alert"><h2>Chưa thể tải danh sách phim</h2><p>{state.error.message}</p><button className="primary-btn" onClick={onRetry}>Thử lại</button></section>;
  const movie = state.items.find(item => item.movie_id === movieId);
  if (movieId && !movie) return <section className="card"><h2>Không tìm thấy phim</h2><button className="secondary-btn" onClick={() => onOpen()}>Khám phá phim khác</button></section>;
  if (movie) return <section className="movie-detail">
    <button className="text-link-btn" onClick={() => onOpen()}>← Tất cả phim</button>
    <div className="detail-grid">
      <img className="detail-poster" src={safeMedia(movie.thumbnail)} alt={movie.title} />
      <div><span className="eyebrow">THE CINEMA EXPERIENCE</span><h1>{movie.title}</h1>
        <p className="movie-detail-meta">{movie.duration_minutes} phút · {movie.category} · {movie.rating_code}</p>
        <p>Khởi chiếu: {movie.release_date || "Chưa có thông tin"}</p>
        <p className="muted-text">Khám phá góc nhìn từ ghế yêu thích. Chọn rạp và suất chiếu để bước vào phòng chiếu 3D.</p>
        <div className="action-row"><button className="primary-btn" onClick={() => onChoose(movie.movie_id)}>Chọn rạp & suất chiếu →</button>
        {safeMedia(movie.trailer) && <a className="secondary-btn" href={safeMedia(movie.trailer)} target="_blank" rel="noopener noreferrer">▷ Xem trailer</a>}</div>
        <p className="priority-seat-notice">Ghế được chọn là vị trí mong muốn. Tình trạng thực tế do tư vấn viên kiểm tra và xác nhận.</p>
      </div>
    </div>
  </section>;
  const featured = state.items[0];
  const visible = state.items.filter(item => item.title.toLocaleLowerCase().includes(query.toLocaleLowerCase()) && (!category || item.category === category));
  return <div className="discovery-page">
    <section className="cinematic-hero">
      {featured && safeMedia(featured.thumbnail) && <img className="hero-art" src={safeMedia(featured.thumbnail)} alt="" />}
      <div className="hero-copy"><span className="eyebrow">CINEMATIC · FUTURISTIC · INTUITIVE</span><h1>Cảm nhận điện ảnh.<br /><em>Chọn góc nhìn của bạn.</em></h1><p>Khám phá phim, bước vào phòng chiếu 3D và tìm vị trí yêu thích trước khi liên hệ tư vấn.</p>
      {featured && <button className="primary-btn" onClick={() => onOpen(featured.movie_id)}>Khám phá {featured.title} ↗</button>}</div>
    </section>
    <section aria-labelledby="discovery-title"><div className="section-heading"><div><span className="eyebrow">NOW SHOWING</span><h2 id="discovery-title">Thế giới điện ảnh</h2></div><span>{state.items.length} phim</span></div>
      <div className="discovery-filters"><label>Tìm phim<input className="text-input" type="search" placeholder="Tên phim bạn muốn xem…" value={query} onChange={event => setQuery(event.target.value)} /></label>
      <label>Thể loại<select className="select-input" value={category} onChange={event => setCategory(event.target.value)}><option value="">Tất cả</option>{Array.from(new Set(state.items.map(item => item.category))).filter(Boolean).map(value => <option key={value}>{value}</option>)}</select></label></div>
      <div className="discovery-grid">{visible.map(item => <article className="poster-card" key={item.movie_id}>
        <button className="poster-link" onClick={() => onOpen(item.movie_id)} aria-label={`Chi tiết ${item.title}`}><img loading="lazy" src={safeMedia(item.thumbnail)} alt={item.title} /><span className="poster-rating">{item.rating_code}</span></button>
        <h3>{item.title}</h3><p>{item.duration_minutes} phút · {item.category}</p><button className="primary-btn" onClick={() => onOpen(item.movie_id)}>Khám phá phim →</button>
      </article>)}</div>{!visible.length && <p role="status" className="card">Không có phim phù hợp. Hãy thử từ khóa hoặc thể loại khác.</p>}
    </section>
    <section className="how-it-works"><span className="eyebrow">YOUR NEXT CINEMA NIGHT</span><h2>Đơn giản từ màn hình đến ghế ngồi.</h2><ol><li><b>01</b>Chọn phim & suất chiếu</li><li><b>02</b>Khám phá phòng chiếu 3D</li><li><b>03</b>Chọn vị trí mong muốn</li><li><b>04</b>Kết nối tư vấn qua Zalo</li></ol></section>
  </div>;
}

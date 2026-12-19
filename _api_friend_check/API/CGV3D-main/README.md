# CGV3D – Nền tảng Hỗ trợ Đặt vé Xem phim 3D (Static 3D Seat Selection + Direct Zalo Contact)

Nền tảng web độc lập hỗ trợ khách hàng tra cứu rạp, phim, suất chiếu, quan sát phòng chiếu trực quan trong không gian 3D (kèm đồng bộ sơ đồ 2D), tự chọn vị trí ghế mong muốn trên sơ đồ phòng chiếu tĩnh và chuyển nhanh thông tin đặt vé sang **Zalo** của người cung cấp vé.

> **Lưu ý nghiệp vụ quan trọng:** CGV3D là **nền tảng hỗ trợ đặt vé độc lập**, **không** phải website chính thức, không trực thuộc và không liên kết thương mại với hệ thống đặt vé chính thức của CGV Cinemas.
>
> **Giới hạn nghiệp vụ của việc chọn ghế:** Vị trí ghế bạn chọn trên CGV3D là **yêu cầu ưu tiên** dựa trên **sơ đồ phòng chiếu tĩnh** (*Static Cinema Layout*), **không** phản ánh trạng thái ghế thời gian thực trên CGV, **không** giữ chỗ hay khóa ghế trên CGV và **không** thực hiện thanh toán hay xuất vé tự động. Tình trạng ghế thực tế, giá vé cuối cùng và thao tác mua vé sẽ được người cung cấp vé kiểm tra, xác nhận và xử lý thủ công qua Zalo.

---

## Mục lục

- [A. Tổng quan dự án](#a-tổng-quan-dự-án)
- [B. Hình ảnh minh họa và Demo](#b-hình-ảnh-minh-họa-và-demo)
- [C. Công nghệ sử dụng](#c-công-nghệ-sử-dụng)
- [D. Kiến trúc hệ thống](#d-kiến-trúc-hệ-thống)
- [E. Cấu trúc thư mục](#e-cấu-trúc-thư-mục)
- [F. Yêu cầu môi trường](#f-yêu-cầu-môi-trường)
- [G. Cài đặt và phát triển Local](#g-cài-đặt-và-phát-triển-local)
- [H. Biến môi trường](#h-biến-môi-trường)
- [I. Cơ sở dữ liệu và Migration](#i-cơ-sở-dữ-liệu-và-migration)
- [J. Tài liệu API](#j-tài-liệu-api)
- [K. Hệ thống Frontend, 3D Seat Selection và Cấu hình Zalo](#k-hệ-thống-frontend-3d-seat-selection-và-cấu-hình-zalo)
- [L. Quy trình nghiệp vụ đặt vé](#l-quy-trình-nghiệp-vụ-đặt-vé)
- [M. Kiểm thử và đảm bảo chất lượng](#m-kiểm-thử-và-đảm-bảo-chất-lượng)
- [N. Quy trình phát triển](#n-quy-trình-phát-triển)
- [O. Xử lý sự cố thường gặp](#o-xử-lý-sự-cố-thường-gặp)
- [P. Bảo mật và dữ liệu nhạy cảm](#p-bảo-mật-và-dữ-liệu-nhạy-cảm)
- [Q. Triển khai hệ thống](#q-triển-khai-hệ-thống)
- [R. Lộ trình phát triển và giới hạn hiện tại](#r-lộ-trình-phát-triển-và-giới-hạn-hiện-tại)
- [S. Checklist bàn giao dành cho Developer](#s-checklist-bàn-giao-dành-cho-developer)

---

## A. Tổng quan dự án

### Mô tả ngắn

**CGV3D – 3D Cinema Booking Assistance Platform** kết hợp backend **FastAPI** với frontend **React + TypeScript + Three.js (`@react-three/fiber`)**. Hệ thống tra cứu chỉ đọc (*read-only*) danh sách rạp, phim và lịch chiếu từ API công khai của CGV Việt Nam, ánh xạ tên phòng chiếu/định dạng sang **cấu hình phòng chiếu tĩnh** (*Static Cinema Layout*), cho phép khách hàng xoay/quan sát phòng chiếu 3D và chọn một hoặc nhiều ghế mong muốn, sau đó tạo bản tóm tắt đặt vé kèm nút mở **Zalo** của người cung cấp vé với nội dung được mã hóa chuẩn xác.

### Mục tiêu cốt lõi

1. Cho phép khách hàng đi trọn hành trình **6 bước** từ chọn rạp → chọn phim → chọn suất chiếu → chọn ghế 3D/2D → xác nhận thông tin → liên hệ qua Zalo **không cần đăng nhập**.
2. Bảo toàn trải nghiệm quan sát cấu trúc phòng chiếu 3D trực quan (màn chiếu, bậc thang hàng ghế, lối đi, phân loại `STANDARD` / `VIP` / `SWEETBOX`, góc nhìn camera và cơ chế dự phòng sơ đồ 2D).
3. **Loại bỏ hoàn toàn** sự phụ thuộc vào API sơ đồ ghế thời gian thực của CGV, loại bỏ cơ chế polling/tạo/lưu `seatmap-snapshots` và luồng báo giá/đơn hàng DB cũ khỏi luồng khách hàng.
4. Tách biệt rạch ròi giữa **Static Cinema Layout** (cấu trúc vật lý phòng chiếu) và **User Seat Selection** (trạng thái ghế khách chọn trên client để gửi sang Zalo).

### Các tính năng đã triển khai trong source code

- **Luồng khách hàng 6 bước hoàn chỉnh không cần đăng nhập:**
  1. **Chọn Rạp (`/`, `/cinemas`):** `CinemaSelectionPage` tải danh sách rạp CGV (`GET /api/v1/cinemas`), lọc theo thành phố/tên rạp và chuyển bước kèm ngữ cảnh rạp.
  2. **Chọn Phim (`/movies`):** `MovieSelectionPage` tải danh sách phim đang chiếu (`GET /api/v1/movies`) hiển thị poster, thể loại, thời lượng và giới hạn độ tuổi.
  3. **Chọn Suất Chiếu (`/showtimes`):** `ShowtimeSelectionPage` tải lịch chiếu theo ngày (`GET /api/v1/showtimes/by-cinema/{cinema_id}` hoặc `by-movie/{movie_id}`), hiển thị ngày chiếu, khung giờ, phòng chiếu và định dạng — **tuyệt đối không** gọi API sơ đồ ghế thời gian thực hay tạo snapshot.
  4. **Phòng chiếu 3D & Chọn ghế tĩnh (`/seats`, `/viewer`):** `StaticSeatSelectionPage` gọi `GET /api/v1/room-layouts/resolve` để nạp cấu hình phòng chiếu tĩnh phù hợp, dựng phòng chiếu 3D (`StaticSeatInstanceBatch` + `GrayboxRoom`) đồng bộ hai chiều với sơ đồ 2D (`Seatmap2D`), hỗ trợ chọn/bỏ chọn nhiều ghế, phân hạng `STANDARD` / `VIP` / `SWEETBOX`, hiển thị danh sách ghế đã chọn, tổng số ghế và thông báo rõ rằng ghế chọn chỉ là vị trí ưu tiên.
  5. **Xác nhận thông tin (`/confirm`):** `BookingConfirmationPage` tổng hợp rạp, phim, ngày, giờ, phòng, danh sách ghế kèm loại ghế, cho phép quay lại chỉnh sửa lựa chọn và không ghi booking request vào DB.
  6. **Liên hệ đặt vé qua Zalo (`/confirm`):** Cấu hình tập trung qua `frontend/src/features/zalo/config/zaloConfig.ts` và biến `VITE_ZALO_*`, dựng tin nhắn mẫu đã mã hóa URL (`encodeURIComponent`), nút CTA chính **"LIÊN HỆ ĐẶT VÉ QUA ZALO"**, đồng thời cung cấp phương án dự phòng sao chép nội dung tin nhắn nếu thiết bị/link Zalo không hỗ trợ điền sẵn văn bản hoặc chưa cấu hình URL Zalo.
- **Registry cấu hình phòng chiếu tĩnh ở Backend (`src/app/services/rooms/static_layouts.py`):** Cung cấp 3 preset mặc định (`standard-auditorium` 280 ghế, `imax-large` 432 ghế, `boutique-vip` 96 ghế), bộ lọc từ khóa theo tên phòng/định dạng và bảng ghi đè theo từng cặp `(cinema_id, room_name)` thông qua các endpoint `GET /api/v1/room-layouts`, `GET /api/v1/room-layouts/resolve` và `GET /api/v1/room-layouts/{layout_id}`.
- **Hạ tầng phòng 3D nội bộ & DB di sản được bảo toàn an toàn:** Các bảng cơ sở dữ liệu và migration Alembic (`0001`–`0009`), cùng API lưu trữ/kiểm định `.glb` (`room_assets.py`) và ánh xạ phòng (`room_mappings.py`) vẫn được giữ lại, không xóa tùy tiện lịch sử schema; trong khi các route `seatmap-snapshots`, `quotes`, `admin/quotes`, `booking-requests`, `admin/booking-requests` đã được gỡ khỏi `src/app/api/router.py` (trả về HTTP `404`).

### Trạng thái phát triển hiện tại

Hệ thống đã hoàn tất tái cấu trúc sang kiến trúc **Static 3D Seat Selection + Direct Zalo Contact** trên cả Backend FastAPI, Frontend React + Three.js và bộ kiểm thử tự động (`pytest` cho backend + `vitest` cho frontend). Các phần mở rộng hạ tầng như đóng gói Docker, CI/CD hoặc nạp vỏ kiến trúc `.glb` tùy chỉnh qua `GLTFLoader` nằm ở [Mục R](#r-lộ-trình-phát-triển-và-giới-hạn-hiện-tại).

### Các nguyên tắc và ràng buộc nghiệp vụ bắt buộc

- **Không phải cổng bán vé chính thức của CGV:** Tuyệt đối không mô tả hệ thống như website đặt vé chính thức của CGV.
- **Không yêu cầu đăng nhập:** Khách truy cập hoàn toàn ẩn danh từ bước chọn rạp tới khi nhấn mở Zalo.
- **Không có trạng thái ghế thật & không giữ chỗ:** Hệ thống không truy vấn trạng thái ghế thời gian thực từ CGV, không hiển thị ghế đã bán giả và việc chọn ghế chỉ mang ý nghĩa gửi vị trí mong muốn cho người cung cấp vé qua Zalo.
- **Không tự động gửi tin nhắn Zalo & không tự động thanh toán:** Người dùng luôn chủ động xem lại nội dung mẫu, nhấn mở Zalo và tự xác nhận gửi tin nhắn; mọi bước kiểm tra ghế trống thực tế trên CGV, báo giá, chuyển khoản và mua vé thủ công diễn ra ngoài hệ thống giữa khách hàng và người cung cấp vé qua Zalo.

---

## B. Hình ảnh minh họa và Demo

Hiện tại trong repository **chưa có sẵn file ảnh chụp màn hình** (`.png`, `.jpg`, `.webp`) hoặc đường dẫn demo trực tuyến (trong thư mục công khai chỉ có `frontend/public/favicon.svg`).

### Hướng dẫn bổ sung ảnh chụp màn hình cho dự án

Khi bổ sung hình ảnh minh họa, hãy chụp từ môi trường chạy local (đảm bảo không để lộ thông tin Zalo cá nhân thật hay cấu hình nội bộ) và lưu vào `docs/assets/screenshots/`:

| Màn hình | Đường dẫn file đề xuất | Đường dẫn ứng dụng cần chụp |
|---|---|---|
| Bước 1 — Chọn Rạp | `docs/assets/screenshots/01-cinema-selection.png` | `http://localhost:5173/` |
| Bước 2 — Chọn Phim | `docs/assets/screenshots/02-movie-selection.png` | `http://localhost:5173/movies` |
| Bước 3 — Chọn Suất chiếu | `docs/assets/screenshots/03-showtime-selection.png` | `http://localhost:5173/showtimes` |
| Bước 4 — Phòng chiếu 3D & Chọn ghế tĩnh | `docs/assets/screenshots/04-static-3d-seats.png` | `http://localhost:5173/seats` (hoặc `/debug/viewer`) |
| Bước 5 & 6 — Xác nhận & Nút Zalo | `docs/assets/screenshots/05-confirm-zalo.png` | `http://localhost:5173/confirm` |

---

## C. Công nghệ sử dụng

| Nhóm công nghệ | Công nghệ & Ràng buộc phiên bản | Vai trò trong CGV3D |
|---|---|---|
| **Backend Runtime & API** | Python `>=3.13`, FastAPI `>=0.165.0`, Uvicorn `>=0.34.0`, Pydantic `>=2.10.6`, `pydantic-settings >=2.8.1`, `python-multipart >=0.0.34` | Cung cấp REST API bất đồng bộ (`/api/v1`), kiểm tra hợp lệ dữ liệu vào/ra, phân giải cấu hình phòng chiếu tĩnh, sinh tài liệu OpenAPI và nhận upload `.glb` quản trị. |
| **HTTP Client & Mật mã học** | `httpx >=0.27.2`, `cryptography >=50.0.2`, `tzdata >=2026.6` | Truy vấn bất đồng bộ chỉ đọc tới API danh mục & lịch chiếu CGV với timeout/retry; xử lý múi giờ `Asia/Ho_Chi_Minh`. |
| **Frontend UI** | React `^18.3.1`, TypeScript `^5.7.2`, Vite `^6.0.6` | Ứng dụng SPA 6 bước cho khách hàng, dùng bộ định tuyến History API nhẹ (`router.tsx`), trạng thái chọn vé lưu trong React Context + `ViewerStore` (`useSyncExternalStore`). |
| **Đồ họa 3D** | Three.js `^0.170.0`, `@react-three/fiber ^8.17.10`, `@react-three/drei ^9.120.4` | Kết xuất mô hình phòng chiếu 3D WebGL, vẽ hàng loạt ghế bằng `THREE.InstancedMesh` (`StaticSeatInstanceBatch`), raycasting chọn ghế, điều khiển góc nhìn camera và khôi phục ngữ cảnh WebGL. |
| **Cơ sở dữ liệu** | PostgreSQL `13+`, `asyncpg >=0.32.0` | Kiểm tra sức khỏe DB (`/api/v1/health/db`), lưu trữ bảng quản trị phòng 3D (`room_assets`, `room_mappings`) và duy trì tương thích với các migration lịch sử. *(Lưu ý: Luồng chọn rạp/phim/suất chiếu/ghế tĩnh/Zalo không cần ghi DB).* |
| **ORM** | `SQLAlchemy[asyncio] >=2.1.9` | SQLAlchemy 2.x async engine và ánh xạ ORM kiểu tĩnh trong `src/app/db/models/`. |
| **Migration** | `Alembic >=1.20.1` | Quản lý lịch sử lược đồ DB bất đồng bộ (`alembic/versions/0001_*` đến `0009_*`). |
| **Kiểm thử & Chất lượng mã** | Backend: `pytest >=9.2.0`, `pytest-asyncio >=1.5.0`<br>Frontend: `vitest ^2.1.8`, `@testing-library/react ^16.1.0`, `jsdom ^25.0.1`, `eslint ^9.17.0`, `prettier ^3.4.2` | Kiểm thử unit, kiểm thử luồng 6 bước end-to-end giả lập API, tương thích DTO, tương tác 3D/2D và kiểm tra TypeScript nghiêm ngặt (`strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`). |
| **Quản lý gói** | Backend: `uv` (`pyproject.toml` + `uv.lock`)<br>Frontend: `npm` (`frontend/package.json` + `frontend/package-lock.json`) | Khóa phiên bản thư viện nhất quán và quản lý môi trường ảo. |
| **Hạ tầng cục bộ** | Lưu trữ file local (`src/app/storage/local.py`), Vite dev proxy | Proxy `/api/v1` và `/health` khi chạy dev local; hiện chưa có cấu hình Docker/CI. |

---

## D. Kiến trúc hệ thống

### Mô tả kiến trúc tổng thể

1. **Frontend SPA (`frontend/`):**
   - Toàn bộ hành trình khách hàng đi qua trạng thái chọn lựa lưu cục bộ trong bộ nhớ ứng dụng (`BookingJourneyContext` tại `AppProviders.tsx` + `ViewerStore` tại `viewerStore.ts`), không yêu cầu đăng nhập và không ghi dữ liệu giao dịch vào database.
   - Tách biệt hai lớp dữ liệu cốt lõi trong module `viewer`:
     - **Static Cinema Layout (`staticCinemaLayout.ts`):** Mô tả cấu trúc vật lý phòng chiếu (tên layout, số hàng, số ghế/hàng, khoảng cách mét, độ dốc bậc thang, quy tắc hạng ghế `STANDARD` / `VIP` / `SWEETBOX`) được nạp từ API `GET /api/v1/room-layouts/resolve`.
     - **User Seat Selection (`userSeatSelection.ts`):** Chỉ quản lý tập ghế khách đang chọn (`selectedSeatIds`), thao tác bật/tắt/xóa sạch và tóm tắt danh sách ghế theo hạng để hiển thị ở Bước 4 và chuyển sang Bước 5–6.
   - Module `zalo` (`zaloConfig.ts`) tập trung cấu hình liên kết Zalo, mẫu tin nhắn, mã hóa URL (`encodeURIComponent`) và hành vi fallback sao chép nội dung.
2. **Backend API (`src/app/`):**
   - `app.main:create_app` khởi tạo `DatabaseManager` và `CGVAdapter` (`httpx.AsyncClient`) trong `lifespan`. Đã gỡ bỏ `CGVSessionManager`, `CGVScheduleBridge`, `SnapshotService` và `PricingService` khỏi `lifespan`.
   - `src/app/api/router.py` chỉ expose các nhóm router phục vụ luồng mới (`health`, `cinemas`, `movies`, `showtimes`, `room_layouts`) cùng các route quản trị tài sản phòng 3D (`room_assets`, `room_mappings`).
3. **Tích hợp nguồn dữ liệu CGV (`src/app/integrations/cgv/`):**
   - Chỉ gọi các endpoint công khai chỉ đọc của CGV Việt Nam (`GET /api/cinema/list`, `/api/movie/list`, `/api/schedule/list`...) để hiển thị rạp, phim và suất chiếu. **Không** gọi API `seatmap` hay `login` CGV trong luồng khách hàng.
4. **Cơ sở dữ liệu PostgreSQL:**
   - Giữ nguyên 9 migration Alembic lịch sử (`0001`–`0009`) nhằm tránh xóa schema ngoài ý muốn; luồng khách hàng chọn ghế tĩnh và liên hệ Zalo hoàn toàn không phụ thuộc vào ghi bảng DB.
5. **Tiến trình chạy nền / Lập lịch:**
   - **Không sử dụng.** Không có background job, seatmap polling hay cron hết hạn snapshot nào trong hệ thống.

### Sơ đồ kiến trúc hệ thống (Mermaid)

```mermaid
flowchart TB
    subgraph Browser["Trình duyệt Client - React 18, Vite, Three.js / R3F"]
        JourneyUI["Luồng 6 bước: Chọn Rạp -> Phim -> Suất chiếu -> Ghế 3D/2D -> Xác nhận -> Zalo"]
        StaticLayoutLayer["Static Cinema Layout Layer - staticCinemaLayout.ts"]
        SeatSelectLayer["User Seat Selection State - userSeatSelection.ts & ViewerStore"]
        ZaloModule["Zalo Contact Config & Message Encoder - zaloConfig.ts"]
    end

    subgraph Backend["FastAPI Backend - src/app/"]
        APIRouter["REST API v1 (/api/v1) & Health (/health)"]
        CatalogRoutes["Routes Danh mục & Lịch chiếu (cinemas, movies, showtimes)"]
        RoomLayoutRoutes["Routes Static Room Layouts (room_layouts)"]
        AdminRoomRoutes["Routes Tài nguyên phòng 3D nội bộ (room_assets, room_mappings)"]
        StaticRegistry["Static Room Layout Registry - static_layouts.py"]
        CGVAdapter["CGVAdapter & CGVNormalizer - httpx Client Chỉ đọc"]
    end

    subgraph External["Hệ thống Bên ngoài & Giao dịch Thủ công"]
        CGVAPI["CGV Vietnam API - Chỉ đọc Danh mục Rạp, Phim & Suất chiếu"]
        ZaloApp["Zalo Người cung cấp vé - Khách tự mở & xác nhận gửi tin nhắn"]
        ManualFulfill["Người cung cấp vé - Kiểm tra ghế thực tế, báo giá & đặt vé CGV thủ công"]
    end

    subgraph LegacyStorage["DB & File Local (Chỉ dùng cho Health DB / Tài nguyên 3D nội bộ)"]
        Postgres[("PostgreSQL Database")]
        LocalStorage[("storage/models")]
    end

    JourneyUI --> StaticLayoutLayer
    JourneyUI --> SeatSelectLayer
    SeatSelectLayer --> ZaloModule
    JourneyUI -->|"HTTPS JSON (Không ghi DB booking)"| APIRouter

    APIRouter --> CatalogRoutes
    APIRouter --> RoomLayoutRoutes
    APIRouter --> AdminRoomRoutes

    CatalogRoutes --> CGVAdapter
    CGVAdapter -->|"Chỉ đọc Rạp / Phim / Suất chiếu (KHÔNG gọi seatmap)"| CGVAPI

    RoomLayoutRoutes --> StaticRegistry
    AdminRoomRoutes --> Postgres
    AdminRoomRoutes --> LocalStorage

    ZaloModule -->|"Mở link Zalo / Fallback sao chép tin nhắn"| ZaloApp
    ZaloApp -.->|"Trao đổi & xác nhận thủ công"| ManualFulfill
```

---

## E. Cấu trúc thư mục

```text
cgv-mcp/
├── .env.example                 # Mẫu biến môi trường backend
├── .gitignore                   # Quy tắc loại trừ .venv, .env, dữ liệu capture, cache
├── .python-version              # Khóa Python 3.13 cho uv
├── alembic.ini                  # Cấu hình Alembic CLI
├── pyproject.toml               # Dependencies Python & cấu hình pytest
├── uv.lock                      # Khóa phiên bản Python packages
├── alembic/
│   ├── env.py                   # Môi trường chạy migration async
│   └── versions/                # 9 migration lịch sử (0001 đến 0009, giữ nguyên)
├── src/
│   ├── app/
│   │   ├── main.py              # Khởi tạo FastAPI, lifespan (DB + CGVAdapter), CORS, X-Request-ID
│   │   ├── core/                # config.py (Pydantic Settings), crypto.py, logging.py
│   │   ├── api/
│   │   │   ├── router.py        # Đăng ký routes active: health, cinemas, movies, showtimes, room_layouts, room_assets, room_mappings
│   │   │   ├── dependencies.py  # Dependency injection & kiểm tra X-Admin-Api-Key
│   │   │   ├── errors.py        # Chuẩn hóa ErrorResponse JSON
│   │   │   └── routes/          # Các HTTP endpoints active + các module legacy chưa mount
│   │   ├── schemas/             # Pydantic schemas (bao gồm room_layouts.py, catalog.py, common.py)
│   │   ├── integrations/cgv/    # CGVAdapter, CGVNormalizer, models, exceptions
│   │   ├── services/
│   │   │   └── rooms/
│   │   │       └── static_layouts.py  # Cấu hình preset phòng chiếu tĩnh & logic phân giải layout
│   │   └── db/                  # DatabaseManager & ORM models
│   └── cgv_mcp/                 # Gói MCP server di sản (tách biệt, không import vào src/app)
├── frontend/
│   ├── .env.example             # Mẫu biến môi trường frontend (VITE_API_BASE_URL + VITE_ZALO_*)
│   ├── package.json             # Thư viện React/Three.js/Vitest và npm scripts
│   ├── vite.config.ts           # Vite dev server (cổng 5173, strictPort), proxy /api/v1 & /health
│   ├── tsconfig.json            # TypeScript strict config
│   ├── eslint.config.js         # ESLint 9 config
│   ├── src/
│   │   ├── app/
│   │   │   ├── App.tsx          # Điều phối 6 màn hình theo router
│   │   │   ├── router.tsx       # Bộ định tuyến History API (/, /cinemas, /movies, /showtimes, /seats, /confirm, /debug/viewer)
│   │   │   └── providers/
│   │   │       └── AppProviders.tsx  # Quản lý state hành trình chọn rạp/phim/suất chiếu/ghế
│   │   ├── components/
│   │   │   ├── common/BookingAssistanceDisclaimer.tsx  # Thông báo nền tảng độc lập & nguyên tắc chọn ghế ưu tiên
│   │   │   └── layout/AppLayout.tsx                    # Thanh điều hướng tiến trình 5/6 bước
│   │   ├── features/
│   │   │   ├── catalog/         # CinemaSelectionPage, MovieSelectionPage, catalogApi, hooks, DTOs
│   │   │   ├── showtimes/       # ShowtimeSelectionPage, showtimesApi, DTOs
│   │   │   ├── viewer/          # Hệ thống phòng chiếu 3D/2D & chọn ghế tĩnh:
│   │   │   │   ├── api/         # roomLayoutsApi.ts (gọi /api/v1/room-layouts*)
│   │   │   │   ├── layout/      # staticCinemaLayout.ts (Static Cinema Layout thuần túy)
│   │   │   │   ├── selection/   # userSeatSelection.ts (User Seat Selection thuần túy)
│   │   │   │   ├── seats/       # SeatRenderer, StaticSeatInstanceBatch, SeatInstanceBatch, seatMaterials, seatGeometry
│   │   │   │   ├── scene/       # RoomSceneRoot, GrayboxRoom, AuditoriumFloor, ScreenAssembly, Aisles
│   │   │   │   ├── camera/      # CameraController, cameraPresets (OVERVIEW, SEAT_SELECTION, FIRST_PERSON_PREVIEW)
│   │   │   │   ├── store/       # viewerStore.ts (tách biệt staticLayout và selectedSeatIds)
│   │   │   │   ├── components/  # StaticSeatSelectionPage, ViewerCanvas, Seatmap2D, ViewerToolbar, ViewerStats, ViewerRoutePlaceholder
│   │   │   │   ├── domain/      # coordinateSystem.ts
│   │   │   │   └── fixtures/    # grayboxRoomFixture.ts (dùng cho /debug/viewer)
│   │   │   ├── booking/         # BookingConfirmationPage (Bước 5 & Bước 6)
│   │   │   └── zalo/            # config/zaloConfig.ts (Cấu hình Zalo tập trung & dựng link/tin nhắn)
│   │   ├── lib/                 # apiClient.ts, env.ts, dateUtils.ts, urlRedaction.ts
│   │   └── styles/              # index.css
│   └── tests/                   # 9 bộ kiểm thử Vitest + React Testing Library & backendFixtures.ts
├── tests/                       # Bộ kiểm thử pytest (bao gồm test_api_v1_room_layouts.py)
└── docs/                        # Tài liệu thiết kế kiến trúc & báo cáo kiểm toán trước đây
```

---

## F. Yêu cầu môi trường

| Công cụ | Phiên bản yêu cầu / tương thích | Căn cứ xác minh & Ghi chú |
|---|---|---|
| **Python** | **`>= 3.13`** (khuyến nghị `3.13.x`) | Quy định trong `pyproject.toml` (`requires-python = ">=3.13"`) và `.python-version`. |
| **uv** | **`>= 0.5`** | Quản lý `.venv` từ `pyproject.toml` và `uv.lock`. |
| **Node.js** | **`^20.0.0` hoặc `>= 22.0.0`** (đã xác minh trên `v24.x`) | Phù hợp cho Vite `^6.0.6` và ESLint `^9.17.0`. |
| **npm** | **`>= 10.0`** (đã xác minh trên `11.x`) | Tương thích `frontend/package-lock.json` (`lockfileVersion: 3`). |
| **PostgreSQL** | **`>= 13`** *(tùy chọn nếu chỉ chạy API danh mục/layout/3D trên dev, bắt buộc cho `/api/v1/health/db`, Alembic và DB tests)* | Hỗ trợ `gen_random_uuid()`, `GENERATED ALWAYS AS ... STORED`, `JSONB`, trigger PL/pgSQL. |
| **Git** | **`>= 2.30`** | Quản lý mã nguồn trên Windows/Linux/macOS. |
| **Trình duyệt Web** | Chrome, Edge hoặc Firefox hỗ trợ **WebGL 1/2** | Hiển thị khung nhìn 3D (nếu tắt WebGL sẽ tự chuyển về sơ đồ 2D dự phòng). |

---

## G. Cài đặt và phát triển Local

Hướng dẫn từng bước cho **Windows PowerShell** (`powershell.exe`). Trên Linux/macOS, các lệnh `uv`, `alembic`, `uvicorn`, `npm` giữ nguyên (chỉ thay `Copy-Item` bằng `cp`).

### Bước 1: Clone repository

- **Thư mục chạy:** Thư mục chứa mã nguồn của bạn.
```powershell
git clone <URL_GIT_REMOTE_CUA_DU_AN> cgv-mcp
Set-Location .\cgv-mcp
```

### Bước 2: Khởi tạo Python 3.13 với `uv`

- **Thư mục chạy:** Thư mục gốc dự án (`cgv-mcp`).
```powershell
uv --version
uv python install 3.13
```

### Bước 3: Cài đặt thư viện Backend

- **Thư mục chạy:** Thư mục gốc dự án (`cgv-mcp`).
```powershell
uv sync
```
- **Kết quả mong đợi:** Tạo thư mục `.venv\` và cài đặt đầy đủ các gói Python theo `uv.lock`.

### Bước 4: Cài đặt thư viện Frontend

- **Thư mục chạy:** `cgv-mcp\frontend`
```powershell
Set-Location .\frontend
npm ci
Set-Location ..
```
- **Kết quả mong đợi:** Đồng bộ `frontend\node_modules` theo `frontend\package-lock.json`. *(Lưu ý: `frontend/node_modules` đang nằm trong lịch sử Git; nếu có diff phát sinh theo OS, tuyệt đối không `git add` thư mục này).*

### Bước 5: Tạo PostgreSQL Database và User *(tùy chọn nếu cần dùng DB & Alembic)*

- **Thư mục chạy:** Thư mục gốc dự án (`cgv-mcp`).
```powershell
psql -h localhost -p 5432 -U postgres -c "CREATE ROLE cgv_app WITH LOGIN PASSWORD '<MAT_KHAU_LOCAL_MANH>';"
psql -h localhost -p 5432 -U postgres -c "CREATE DATABASE cgv3d OWNER cgv_app ENCODING 'UTF8';"
psql -h localhost -p 5432 -U postgres -d cgv3d -c "GRANT ALL PRIVILEGES ON SCHEMA public TO cgv_app;"
```
- **Lưu ý:** Nếu mật khẩu có ký tự `@`, `:`, `/`, `#`, cần URL-encode khi đưa vào `DATABASE_URL` (ví dụ `@` → `%40`).

### Bước 6: Cấu hình biến môi trường (Backend & Frontend/Zalo)

- **Thư mục chạy:** Thư mục gốc dự án (`cgv-mcp`).
```powershell
Copy-Item .env.example .env
Copy-Item frontend\.env.example frontend\.env
```
- Mở `.env` (backend) cập nhật `DATABASE_URL` (nếu dùng PostgreSQL local) và đảm bảo:
  ```ini
  APP_ENV=development
  DATABASE_URL=postgresql+asyncpg://cgv_app:<MAT_KHAU_DA_URL_ENCODE>@localhost:5432/cgv3d
  CGV_BASE_API_URL=https://www.cgv.vn/en
  CGV_USER_AGENT=CGV Cinema/2.10.22 (iPhone; iOS 18.3.1; Scale/3.00)
  CGV_X_DEVICE=iOS_2.10.22
  ```
  *(Lưu ý: Trong luồng khách hàng mới sử dụng sơ đồ tĩnh + Zalo, bạn **không** cần điền `CGV_EMAIL`, `CGV_PASSWORD` hay `CGV_SIGNATURE_SECRET_KEY` vì hệ thống không còn gọi API seatmap CGV).*
- Mở `frontend\.env` để cấu hình Zalo của người cung cấp vé:
  ```ini
  VITE_API_BASE_URL=
  VITE_ZALO_CONTACT_URL=https://zalo.me/<SO_DIEN_THOAI_HOAC_ID_ZALO_THAT>
  VITE_ZALO_ID=<SO_DIEN_THOAI_HOAC_ID_ZALO_THAT>
  VITE_ZALO_DISPLAY_NAME=Người cung cấp vé CGV3D
  VITE_ZALO_CTA_TEXT=LIÊN HỆ ĐẶT VÉ QUA ZALO
  VITE_ZALO_MESSAGE_QUERY_PARAM=text
  ```

### Bước 7: Chạy Database Migrations *(khi dùng PostgreSQL)*

- **Thư mục chạy:** Thư mục gốc dự án (`cgv-mcp`).
```powershell
uv run alembic upgrade head
uv run alembic current
```
- **Kết quả mong đợi:** Hiển thị mốc `0009_align_booking_requests_sprint3_3_fields (head)`.

### Bước 8: Khởi chạy Backend FastAPI

- **Thư mục chạy:** Thư mục gốc dự án (`cgv-mcp`).
```powershell
uv run uvicorn app.main:app --app-dir src --reload --host 127.0.0.1 --port 8000
```
- **Kết quả mong đợi:** `Uvicorn running on http://127.0.0.1:8000`. Không được bỏ `--app-dir src`.

### Bước 9: Khởi chạy Frontend Vite

- **Thư mục chạy:** `cgv-mcp\frontend` (mở cửa sổ PowerShell thứ hai).
```powershell
Set-Location .\frontend
npm run dev
```
- **Kết quả mong đợi:** `VITE v6.x.x ready` và `Local: http://localhost:5173/`.

### Bước 10: Kiểm tra ứng dụng hoạt động

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod http://127.0.0.1:8000/api/v1/room-layouts
```
Mở trình duyệt tại:
- `http://localhost:5173/` — Trang Bước 1: Chọn rạp.
- `http://localhost:5173/debug/viewer` — Môi trường thử nghiệm phòng chiếu 3D độc lập.
- `http://127.0.0.1:8000/docs` — Tài liệu OpenAPI (Swagger UI).

---

## H. Biến môi trường

### 1. Cấu hình Backend (`.env`)

| Variable | Required | Description | Example |
|---|---|---|---|
| `DATABASE_URL` | **Có** (theo validator `Settings`) | Chuỗi kết nối PostgreSQL async (`postgresql+asyncpg://...`). Luồng khách hàng tĩnh không ghi DB, nhưng app vẫn nạp cấu hình này cho DB pool & `/api/v1/health/db`. | `postgresql+asyncpg://cgv_app:MyPass@localhost:5432/cgv3d` |
| `CGV_BASE_API_URL` | Không (mặc định `https://www.cgv.vn/en`) | URL gốc API chỉ đọc của CGV Việt Nam (dùng cho danh mục rạp, phim và lịch chiếu). | `https://www.cgv.vn/en` |
| `CGV_USER_AGENT` | Không | Header `User-Agent` gửi CGV. Nên dùng `2.10.22` thay vì bản `2.9.4` cũ trong `.env.example`. | `CGV Cinema/2.10.22 (iPhone; iOS 18.3.1; Scale/3.00)` |
| `CGV_X_DEVICE` | Không | Header `X-Device` gửi CGV. | `iOS_2.10.22` |
| `APP_NAME` | Không | Tên ứng dụng FastAPI. Mặc định `CGV 3D Booking Assistance API`. | `"CGV 3D Booking Assistance API"` |
| `APP_ENV` | Không | `development`, `test`, `staging`, `production`. Ở `production`, `/docs` tự tắt. | `development` |
| `DEBUG` | Không | Bật/tắt debug log SQLAlchemy/FastAPI (`false` ở production). | `false` |
| `API_V1_PREFIX` | Không | Tiền tố API v1. Mặc định `/api/v1`. | `/api/v1` |
| `CORS_ORIGINS` | Không | Danh sách origin trình duyệt được phép. Mặc định `http://localhost:5173,http://127.0.0.1:5173`. | `http://localhost:5173,http://127.0.0.1:5173` |
| `LOG_LEVEL` | Không | Cấp độ log Python (`INFO`, `DEBUG`, `WARNING`, `ERROR`). | `INFO` |
| `ADMIN_API_KEY` | Có nếu gọi API quản trị `.glb` / mapping | Khóa kiểm tra header `X-Admin-Api-Key` cho `room_assets` và `room_mappings`. | `<chuoi_hex_ngau_nhien>` |
| `ASSET_CAPABILITY_SECRET` | Có điều kiện | Khóa HMAC ký token tải file `.glb` cho route `room_assets`. | `<chuoi_hex_64_ky_tu>` |
| `STORAGE_LOCAL_ROOT` | Không | Thư mục lưu trữ file `.glb` (mặc định `storage`). | `storage` |

*(Các biến `CGV_EMAIL`, `CGV_PASSWORD`, `CGV_SIGNATURE_SECRET_KEY`, `QUOTE_OFFER_TTL_MINUTES`, `IDEMPOTENCY_*` thuộc các service lịch sử không còn được gọi trong luồng khách hàng mới).*

### 2. Cấu hình Frontend & Zalo (`frontend/.env`)

| Variable | Required | Description | Example |
|---|---|---|---|
| `VITE_API_BASE_URL` | Không | Origin backend khi deploy khác domain. Để trống ở local để dùng Vite dev proxy (`/api/v1` → `http://127.0.0.1:8000`). | `http://localhost:8000` |
| `VITE_ZALO_CONTACT_URL` | **Khuyến nghị có** (cho nút mở Zalo thật) | Đường dẫn liên hệ Zalo của người cung cấp vé (`https://zalo.me/...` hoặc `zalo://...`). Nếu chứa placeholder như `YOUR_ZALO_PHONE_OR_ID`, UI hiển thị trạng thái chưa cấu hình và fallback sao chép tin nhắn. | `https://zalo.me/0901234567` |
| `VITE_ZALO_ID` | Không | SĐT hoặc ID Zalo hiển thị cho khách (tự trích từ `VITE_ZALO_CONTACT_URL` nếu để trống). | `0901234567` |
| `VITE_ZALO_DISPLAY_NAME` | Không | Tên người cung cấp vé hiển thị trên màn hình xác nhận. Mặc định: `Người cung cấp vé CGV3D`. | `Hỗ trợ vé CGV3D` |
| `VITE_ZALO_CTA_TEXT` | Không | Nhãn nút hành động chính ở Bước 6. Mặc định: `LIÊN HỆ ĐẶT VÉ QUA ZALO`. | `LIÊN HỆ ĐẶT VÉ QUA ZALO` |
| `VITE_ZALO_MESSAGE_QUERY_PARAM` | Không | Tên query parameter đính kèm nội dung đặt vé đã `encodeURIComponent` (mặc định `text`; để chuỗi rỗng nếu muốn mở link `https://zalo.me/<phone>` thuần mà không thêm query param). | `text` |

---

## I. Cơ sở dữ liệu và Migration

- Luồng khách hàng mới (**Chọn rạp → Phim → Suất chiếu → Chọn ghế tĩnh 3D/2D → Xác nhận → Zalo**) **không** đọc/ghi bất kỳ bảng database nào.
- Tuy nhiên, toàn bộ **9 bản migration Alembic** (`alembic/versions/0001_*` đến `0009_*`) và lược đồ 14 bảng lịch sử trong `src/app/db/models/` vẫn được giữ nguyên vẹn để tránh phá vỡ dữ liệu lịch sử hoặc các tính năng quản trị phòng 3D nội bộ (`room_assets`, `room_mappings`).

### Lệnh Alembic chuẩn (chạy tại thư mục gốc `cgv-mcp`)

```powershell
uv run alembic current
uv run alembic heads
uv run alembic upgrade head
uv run alembic downgrade -1
```

> **Lưu ý:** Các migration `0007`, `0008` và `0009` có chốt chặn bảo vệ dữ liệu (`RuntimeError` khi `downgrade` nếu bảng lịch sử còn dữ liệu).

---

## J. Tài liệu API

- **Base URL Local:** `http://127.0.0.1:8000`
- **API Prefix:** `/api/v1`
- **Swagger UI:** `http://127.0.0.1:8000/docs` (tự tắt khi `APP_ENV=production`)
- **Quy ước Response:**
  - Thành công: `{ "data": ..., "meta": { "request_id": "..." } }`
  - Lỗi: `{ "error": { "code": "...", "message": "..." }, "meta": { "request_id": "..." } }`

### Các Endpoint đã xác minh trong `src/app/api/router.py`

#### 1. Health & Readiness
| Method | Đường dẫn | Quyền truy cập | Chức năng |
|---|---|---|---|
| `GET` | `/health` | Công khai | Kiểm tra tiến trình FastAPI đang chạy. |
| `GET` | `/api/v1/health` | Công khai | Kiểm tra tiến trình dịch vụ dưới `/api/v1`. |
| `GET` | `/api/v1/health/db` | Công khai | Kiểm tra kết nối PostgreSQL qua `SELECT 1`. |

#### 2. Danh mục Rạp, Phim & Suất chiếu (Read-Only CGV)
| Method | Đường dẫn | Quyền truy cập | Chức năng |
|---|---|---|---|
| `GET` | `/api/v1/cinemas` | Công khai | Lấy danh sách rạp CGV đã chuẩn hóa (không gọi API seatmap). |
| `GET` | `/api/v1/movies` | Công khai | Lấy danh sách phim đang chiếu đã chuẩn hóa. |
| `GET` | `/api/v1/showtimes/by-cinema/{cinema_id}?date=YYYY-MM-DD` | Công khai | Lấy lịch chiếu theo rạp và ngày ISO (`YYYY-MM-DD`). |
| `GET` | `/api/v1/showtimes/by-movie/{movie_id}?date=YYYY-MM-DD` | Công khai | Lấy lịch chiếu theo mã phim và ngày ISO (`YYYY-MM-DD`). |

#### 3. Cấu hình Phòng chiếu Tĩnh (Static Cinema Room Layouts)
| Method | Đường dẫn | Quyền truy cập | Chức năng |
|---|---|---|---|
| `GET` | `/api/v1/room-layouts` | Công khai | Liệt kê tất cả cấu hình phòng chiếu tĩnh (`standard-auditorium`, `imax-large`, `boutique-vip`). |
| `GET` | `/api/v1/room-layouts/resolve?cinema_id=...&room_name=...&format_name=...` | Công khai | Ánh xạ rạp/tên phòng/định dạng suất chiếu sang cấu hình phòng tĩnh phù hợp nhất (không gọi CGV seatmap). |
| `GET` | `/api/v1/room-layouts/{layout_id}` | Công khai | Xem chi tiết một cấu hình phòng chiếu tĩnh; trả `404 ROOM_LAYOUT_NOT_FOUND` nếu không tồn tại. |

#### 4. Tài nguyên Phòng 3D & Ánh xạ Phòng nội bộ (Admin)
| Method | Đường dẫn | Quyền truy cập | Chức năng |
|---|---|---|---|
| `POST` | `/api/v1/admin/rooms/{room_id}/models/{room_model_id}/assets` | `X-Admin-Api-Key` | Upload và kiểm định file `.glb`. |
| `GET` | `/api/v1/admin/room-model-versions/{version_id}/asset` | `X-Admin-Api-Key` | Kiểm tra metadata và hash SHA-256 của `.glb`. |
| `GET` | `/api/v1/assets/room-model-versions/{version_id}?token=...` | `?token=` Capability | Truyền phát file nhị phân `.glb` hỗ trợ Byte-Range (`206`). |
| `GET` / `POST` | `/api/v1/admin/cinemas/{cinema_id}/room-mappings` | `X-Admin-Api-Key` | Liệt kê và tạo ánh xạ nhãn phòng CGV. |
| `POST` | `/api/v1/admin/room-mappings/{mapping_id}/verify` \| `resolve-conflict` \| `status` | `X-Admin-Api-Key` | Xác minh, xử lý xung đột hoặc đổi trạng thái ánh xạ phòng. |

#### 5. Các Endpoint đã ngừng sử dụng và gỡ khỏi Router (trả HTTP `404`)
Để tránh tạo snapshot hay giao dịch đặt vé giả trong luồng mới, các nhánh sau **không còn được mount** trên ứng dụng FastAPI:
- `/api/v1/seatmap-snapshots*` (tạo/đọc snapshot sơ đồ ghế thời gian thực và `/viewer` cũ)
- `/api/v1/quotes*` và `/api/v1/admin/quotes*`
- `/api/v1/booking-requests*` và `/api/v1/admin/booking-requests*`

---

## K. Hệ thống Frontend, 3D Seat Selection và Cấu hình Zalo

### 1. Phân biệt Static Seatmap và Real-Time Seatmap

| Tiêu chí | Real-Time Seatmap (Luồng cũ đã loại bỏ) | Static Seatmap (Kiến trúc mới đang chạy) |
|---|---|---|
| **Nguồn dữ liệu** | Gọi API `seatmap` của CGV kèm phiên đăng nhập operator (`CGVSessionManager`) | Đọc cấu hình hình học & danh sách ghế tĩnh từ `GET /api/v1/room-layouts/resolve` (`static_layouts.py`) |
| **Lưu trữ DB** | Tạo và lưu `cgv_source_snapshots` + `pricing_snapshots` mỗi lần mở suất chiếu | **Không** tạo và **không** lưu snapshot vào DB |
| **Trạng thái ghế** | Hiển thị `AVAILABLE` / `SOLD` / `UNKNOWN` theo thời điểm chụp | Chỉ hiển thị cấu trúc ghế và hạng ghế (`STANDARD`, `VIP`, `SWEETBOX`). Không phân biệt còn trống/đã bán |
| **Trạng thái khách chọn** | Lưu thành báo giá `DRAFT` / `BookingRequest` trong DB | Lưu thuần túy trong state frontend (`ViewerStore` + `BookingJourneyContext`) để gửi sang Zalo |
| **Ý nghĩa nghiệp vụ** | Khóa bước tạo báo giá nháp cho operator | Chỉ là **vị trí ghế ưu tiên/mong muốn**; người cung cấp vé kiểm tra tình trạng thật trên CGV sau khi nhận tin nhắn Zalo |

### 2. Kiến trúc Tách lớp 3D Seat Selection

- **Định tuyến (`frontend/src/app/router.tsx`):**
  - `/` hoặc `/cinemas` → `CinemaSelectionPage` (Bước 1)
  - `/movies` → `MovieSelectionPage` (Bước 2)
  - `/showtimes` → `ShowtimeSelectionPage` (Bước 3)
  - `/seats` hoặc `/viewer` → `StaticSeatSelectionPage` (Bước 4)
  - `/confirm` → `BookingConfirmationPage` (Bước 5 & Bước 6)
  - `/debug/viewer` → `ViewerRoutePlaceholder` (phòng chiếu graybox thử nghiệm)
- **Tách biệt Layout Tĩnh và Lựa chọn Ghế:**
  - `frontend/src/features/viewer/layout/staticCinemaLayout.ts`: Định nghĩa `StaticCinemaLayout`, `StaticSeat` (`seatId`, `rowLabel`, `seatNumber`, `rowIndex`, `columnIndex`, `category`, `position`), hàm sinh tọa độ không gian 3D `buildStaticCinemaLayout(...)` và quy chuẩn màu sắc/kích thước. Không chứa bất kỳ cờ `isSold` hay `selected` nào.
  - `frontend/src/features/viewer/selection/userSeatSelection.ts`: Chứa các hàm thuần (`toggleSeatSelection`, `buildSeatSelectionSummary`, `formatSelectedSeatsForMessage`) để thêm/bớt/xóa ghế trong danh sách chọn của khách, nhóm số lượng theo hạng `STANDARD` / `VIP` / `SWEETBOX`.
  - `frontend/src/features/viewer/store/viewerStore.ts`: Lưu riêng `staticLayout` và `selectedSeatIds` (tương thích cả chế độ `GRAYBOX_SANDBOX` cho `/debug/viewer`), không giữ dữ liệu snapshot hay trạng thái ghế thật từ CGV.
- **Cơ chế hoạt động của 3D Seat Selection & 2D Fallback:**
  - `ViewerCanvas.tsx` dựng cảnh WebGL (`frameloop="demand"`) bên trong `RoomSceneRoot` với hệ tọa độ phải chuẩn glTF 2.0 (`coordinateSystem.ts`, đơn vị mét, gốc `SCREEN_BOTTOM_CENTER`).
  - Vỏ phòng chiếu được dựng procedural bằng `GrayboxRoom.tsx` (sàn bậc thang `AuditoriumFloor`, lối đi có đèn dẫn hướng `Aisles`, màn chiếu `ScreenAssembly`, tường tiêu âm).
  - `StaticSeatInstanceBatch.tsx` kết xuất hàng loạt toàn bộ ghế của `StaticCinemaLayout` bằng **2 `THREE.InstancedMesh`** (phần thân ghế đổi màu theo hạng & trạng thái chọn/hover qua `resolveStaticSeatColorHex` trong `seatMaterials.ts` + phần tay vịn).
  - Raycasting (`onClick`, `onPointerMove`, `onPointerOut`) ánh xạ `instanceId` trực tiếp sang `StaticSeat.seatId` để chọn/bỏ chọn ngay trong không gian 3D, đồng bộ tức thời với bảng sơ đồ ghế phẳng `Seatmap2D.tsx`.
  - `CameraController.tsx` cung cấp 3 góc nhìn: `OVERVIEW` (toàn cảnh phòng), `SEAT_SELECTION` (góc nhìn chọn ghế rõ nhất) và `FIRST_PERSON_PREVIEW` (góc nhìn từ khu vực khán giả hướng về màn hình).
  - Nếu thiết bị không hỗ trợ WebGL (`detectWebGLSupport()`) hoặc người dùng chuyển chế độ, giao diện cung cấp đầy đủ sơ đồ 2D tương tác ngay bên cạnh/thay thế 3D.

### 3. Cách cấu hình, thêm hoặc chỉnh sửa Cinema Layout

Cấu hình phòng chiếu tĩnh nằm tập trung ở backend tại `src/app/services/rooms/static_layouts.py`:

1. **Các preset hiện có trong `STATIC_ROOM_LAYOUTS`:**
   - `standard-auditorium`: 14 hàng × 20 ghế = 280 ghế (`A–D`: `STANDARD`, `E–L`: `VIP`, `M–N`: `SWEETBOX`).
   - `imax-large`: 18 hàng × 24 ghế = 432 ghế (`A–E`: `STANDARD`, `F–P`: `VIP`, `Q–R`: `SWEETBOX`).
   - `boutique-vip`: 8 hàng × 12 ghế = 96 ghế (`A–F`: `VIP`, `G–H`: `SWEETBOX`).
2. **Cách thêm một cấu hình phòng chiếu mới:**
   - Mở `src/app/services/rooms/static_layouts.py` và thêm một `StaticRoomLayoutSchema` mới vào tuple `STATIC_ROOM_LAYOUTS` với `layout_id`, `layout_name`, `dimensions` (`row_count`, `seats_per_row`, khoảng cách mét, độ cao bậc thang `first_row_elevation_y`, `row_elevation_step_y`) và `row_tiers` (khoảng `from_row_index`..`to_row_index` cho từng `STANDARD` / `VIP` / `SWEETBOX`).
   - Cập nhật quy tắc tự động chọn trong `resolve_static_room_layout(...)`:
     - Để gán cố định một phòng cụ thể của một rạp, thêm mục vào `CINEMA_ROOM_LAYOUT_OVERRIDES`:
       ```python
       CINEMA_ROOM_LAYOUT_OVERRIDES[("006", "CINEMA 5")] = "imax-large"
       ```
     - Hoặc bổ sung từ khóa nhận diện vào `_LARGE_FORMAT_KEYWORDS` / `_BOUTIQUE_KEYWORDS`.
   - Frontend sẽ tự động nhận cấu hình mới qua `GET /api/v1/room-layouts/resolve` mà không cần sửa lại mã 3D.

### 4. Cách cấu hình Zalo (Tập trung tại `zaloConfig.ts`)

- Không hardcode link Zalo ở các component UI; toàn bộ cấu hình đọc từ `frontend/.env` thông qua `frontend/src/features/zalo/config/zaloConfig.ts`:
  - `resolveZaloContactConfig()`: đọc `VITE_ZALO_CONTACT_URL`, `VITE_ZALO_ID`, `VITE_ZALO_DISPLAY_NAME`, `VITE_ZALO_CTA_TEXT`, `VITE_ZALO_MESSAGE_QUERY_PARAM`, tự động phát hiện placeholder (`YOUR_ZALO_PHONE_OR_ID`...) để bật cảnh báo an toàn thay vì mở link hỏng.
  - `buildZaloBookingMessage(input)`: điền mẫu `DEFAULT_ZALO_MESSAGE_TEMPLATE`:
    ```text
    Xin chào, tôi muốn đặt vé với thông tin:

    Rạp: CGV ...
    Phim: ...
    Ngày chiếu: ...
    Giờ chiếu: ...
    Phòng: ...
    Ghế mong muốn: ...
    ```
  - `buildZaloContactLink(input, config)`: mã hóa tin nhắn bằng `encodeURIComponent(message)`.
- **Ứng xử trung thực với Zalo Deep Link & Fallback:**
  - Nếu `VITE_ZALO_MESSAGE_QUERY_PARAM` được cấu hình (mặc định `text`), URL mở ra dạng `<baseUrl>?text=<encoded>` (giữ nguyên query hiện có nếu dùng `&`). Nếu để rỗng `""`, hệ thống mở thẳng URL profile `https://zalo.me/<id>`.
  - Vì không phải mọi liên kết `zalo.me` trên mọi thiết bị đều tự điền nội dung tin nhắn, **hệ thống không bao giờ giả định hay tự gửi tin nhắn**; tại `/confirm` luôn hiển thị khung xem trước nội dung và nút **"Sao chép nội dung tin nhắn"** để khách dán vào khung chat Zalo một cách chắc chắn ngay cả khi thiết bị không hỗ trợ prefill hoặc chưa cấu hình `VITE_ZALO_CONTACT_URL`.

---

## L. Quy trình nghiệp vụ đặt vé

```mermaid
flowchart LR
    S1["1. Chọn Rạp - /"] --> S2["2. Chọn Phim - /movies"]
    S2 --> S3["3. Chọn Ngày & Suất chiếu - /showtimes"]
    S3 --> S4["4. Xem Phòng 3D & Chọn Ghế tĩnh - /seats"]
    S4 --> S5["5. Xác nhận thông tin - /confirm"]
    S5 --> S6["6. Mở Zalo & Khách tự gửi tin nhắn"]
    S6 -.->|"Ngoài hệ thống"| S7["7. Người cung cấp vé kiểm tra CGV, báo giá & mua vé thủ công"]
```

1. **Chọn rạp *(Trong hệ thống)*:** Khách không cần đăng nhập, xem tên/địa chỉ rạp và chọn rạp muốn đi.
2. **Chọn phim *(Trong hệ thống)*:** Khách xem thông tin phim (poster, thể loại, thời lượng, độ tuổi) và chọn phim.
3. **Chọn ngày & suất chiếu *(Trong hệ thống)*:** Khách chọn ngày và khung giờ chiếu (có tên phòng chiếu/định dạng nếu CGV cung cấp). Không gọi API seatmap CGV.
4. **Quan sát phòng 3D & chọn ghế ưu tiên *(Trong hệ thống)*:** Hệ thống hiển thị mô hình phòng chiếu 3D tĩnh tương ứng phòng/định dạng suất chiếu, cho phép xoay/phóng to, bấm chọn/bỏ chọn nhiều ghế trên 3D hoặc 2D và hiển thị lưu ý: *"Vị trí ghế bạn chọn là yêu cầu ưu tiên. Tình trạng ghế thực tế sẽ được người cung cấp vé kiểm tra và xác nhận."*
5. **Xác nhận lựa chọn *(Trong hệ thống)*:** Màn hình tổng hợp Rạp, Phim, Ngày chiếu, Giờ chiếu, Phòng chiếu, danh sách ghế + loại ghế; cho phép quay lại Bước 4 hoặc Bước 3 để sửa bất cứ lúc nào.
6. **Liên hệ đặt vé qua Zalo *(Mở kênh ngoài hệ thống)*:** Khách nhấn **"LIÊN HỆ ĐẶT VÉ QUA ZALO"** (hoặc sao chép tin nhắn mẫu nếu mở link không hỗ trợ điền sẵn), mở ứng dụng/web Zalo và chủ động bấm gửi tin nhắn cho người cung cấp vé.
7. **Kiểm tra ghế thật & hoàn tất đặt vé *(Thủ công ngoài hệ thống)*:** Người cung cấp vé nhận yêu cầu trên Zalo, kiểm tra ghế thực tế và giá vé trên tài khoản CGV được quản lý riêng, xác nhận thanh toán với khách và gửi mã vé/QR qua Zalo.

---

## M. Kiểm thử và đảm bảo chất lượng

### 1. Kiểm thử Backend (`pytest`)

Chạy từ **thư mục gốc dự án (`cgv-mcp`)**:

```powershell
# Chạy kiểm thử API static room layouts + catalog/showtimes + gỡ bỏ routes cũ
uv run pytest tests/test_api_v1_room_layouts.py tests/test_api_v1_catalog_and_snapshots.py tests/test_api_v1_3d_viewer.py tests/test_foundation.py -m "not integration" -v

# Chạy toàn bộ unit tests không cần PostgreSQL (trừ test DB chưa gắn marker trong test_viewer_audit_and_hardening)
uv run pytest -m "not integration" -k "not test_query_count_invariance_and_response_security_headers_postgresql" -v
```

- Các test đánh dấu `@pytest.mark.integration` hoặc kiểm thử PostgreSQL trực tiếp yêu cầu PostgreSQL đang chạy khớp với `DATABASE_URL`.

### 2. Kiểm thử & Kiểm tra chất lượng Frontend (`vitest`, `tsc`, `eslint`, `vite build`)

Chạy tại **thư mục `cgv-mcp\frontend`**:

```powershell
Set-Location .\frontend

# Chạy toàn bộ 9 bộ test (55 test cases): chọn rạp, phim, suất chiếu, 3D/2D seat selection,
# tách biệt static layout & selection, xác nhận thông tin, mã hóa URL Zalo, fallback khi thiếu config
npm test

# Kiểm tra TypeScript strict
npm run typecheck

# Kiểm tra ESLint
npm run lint

# Biên dịch và đóng gói production
npm run build
```

### 3. Độ phủ kiểm thử

Cả `pyproject.toml` và `frontend/package.json` hiện chưa cài đặt plugin đo độ phủ mã nguồn tự động (`pytest-cov`, `@vitest/coverage-v8`), nên tài liệu không đưa ra con số coverage ước đoán.

---

## N. Quy trình phát triển

- **Tách biệt trách nhiệm lớp dữ liệu:** Không gộp `staticCinemaLayout.ts` (cấu trúc phòng vật lý) và `userSeatSelection.ts` (trạng thái chọn ghế tạm thời của người dùng) thành hệ thống theo dõi ghế đã bán thời gian thực.
- **Đồng bộ DTO Backend ↔ Frontend:** Khi mở rộng `src/app/schemas/room_layouts.py` hoặc `catalog.py`, phải cập nhật đồng bộ `frontend/src/features/*/types/*.dto.ts` và kiểm tra bằng `npm run typecheck` + `tests/dtoCompatibility.test.ts`.
- **Giữ nguyên lịch sử Migration:** Không xóa file trong `alembic/versions/` hay xóa bảng DB lịch sử khi chưa rà soát đầy đủ phụ thuộc.
- **Quy ước nhánh & commit đề xuất *(convention đề xuất — chưa bật Git hooks)*:**
  - Nhánh: `feat/<pham-vi>-<mo-ta>`, `fix/<pham-vi>-<mo-ta>`, `docs/<mo-ta>`
  - Commit: `feat(viewer): ...`, `refactor(booking): ...`, `test(zalo): ...`, `docs(readme): ...`

---

## O. Xử lý sự cố thường gặp

| Triệu chứng / Lỗi | Nguyên nhân thực tế | Cách khắc phục |
|---|---|---|
| Nút Zalo báo chưa cấu hình hoặc hiện cảnh báo cấu hình placeholder | `VITE_ZALO_CONTACT_URL` / `VITE_ZALO_ID` trong `frontend/.env` chưa đổi khỏi `YOUR_ZALO_PHONE_OR_ID` hoặc chưa khởi động lại Vite sau khi sửa `.env`. | Cập nhật URL Zalo thật trong `frontend\.env` và khởi động lại `npm run dev`. |
| Mở Zalo không tự điền sẵn văn bản tin nhắn | Một số nền tảng/liên kết profile `zalo.me/<sdt>` chỉ mở khung chat mà không đọc query param `text`. | Khách hàng bấm nút **"Sao chép nội dung tin nhắn"** ngay trên trang `/confirm` để dán nhanh vào Zalo; hoặc bỏ trống `VITE_ZALO_MESSAGE_QUERY_PARAM=` nếu chỉ muốn mở link profile thuần. |
| `ValueError: Invalid DATABASE_URL host; if your password contains '@'...` | Mật khẩu PostgreSQL trong `DATABASE_URL` chứa `@` chưa được URL-encode. | Đổi `@` thành `%40` (hoặc ký tự đặc biệt tương ứng) trong `.env`. |
| Frontend gọi API `/api/v1/...` bị `NetworkError` / `ECONNREFUSED` | Chưa chạy Uvicorn trên `127.0.0.1:8000` hoặc `VITE_API_BASE_URL` trỏ sai cổng. | Chạy backend bằng `uv run uvicorn app.main:app --app-dir src --reload --host 127.0.0.1 --port 8000` và để trống `VITE_API_BASE_URL` khi dev local. |
| Lỗi `Port 5173 is already in use` | `vite.config.ts` bật `strictPort: true` và cổng `5173` đang bị tiến trình cũ chiếm. | Tắt tiến trình chiếm cổng `5173` bằng `Stop-Process -Id <PID> -Force` rồi chạy lại `npm run dev`. |
| `ModuleNotFoundError: No module named 'app'` | Chạy `uvicorn` thiếu `--app-dir src`. | Chạy từ thư mục gốc `cgv-mcp` với đầy đủ `--app-dir src`. |

---

## P. Bảo mật và dữ liệu nhạy cảm

1. **Không commit `.env` / `frontend/.env`** chứa cấu hình cục bộ, `DATABASE_URL` hoặc thông tin riêng tư.
2. **Không commit API key / secrets:** `ADMIN_API_KEY`, `ASSET_CAPABILITY_SECRET`, `IDEMPOTENCY_ENCRYPTION_KEY`, `CGV_SIGNATURE_SECRET_KEY`.
3. **Không commit cookies, token, session data hay HTTP capture CGV** (`cgv_capture/`, `seatmap_result.json`, file HAR/log).
4. **Không commit bản sao lưu DB** (`.sql`, `.dump`, `.bak`, `.sqlite`, `.db`) hoặc hồ sơ trình duyệt (`cgv_pw_profile/`).
5. **Không đưa secrets quản trị vào biến `VITE_*`:** Mọi biến `VITE_*` (như `VITE_ZALO_*`) đều được nhúng công khai vào bundle JavaScript phía trình duyệt; tuyệt đối không đặt `ADMIN_API_KEY` hay mật khẩu CGV vào `frontend/.env`.
6. **Lưu ý `.gitignore`:** `frontend/node_modules/`, `frontend/dist/`, `storage/` và file dump `*.sql` chưa được `.gitignore` loại trừ tự động — luôn kiểm tra `git status` trước khi commit.

---

## Q. Triển khai hệ thống

**Quy trình triển khai (Deployment) hiện chưa được chuẩn hóa trong repository** (chưa có `Dockerfile`, `docker-compose.yml`, cấu hình Nginx/Caddy hay pipeline CI/CD).

Các thành phần cần chuẩn bị khi triển khai thực tế:
1. Build frontend tĩnh (`npm run build` trong `frontend/` tạo `frontend/dist/`) kèm đầy đủ biến `VITE_ZALO_*` và `VITE_API_BASE_URL` tại thời điểm build.
2. Chạy FastAPI backend qua Gunicorn + `UvicornWorker` hoặc Uvicorn trên máy chủ ASGI phía sau Reverse Proxy HTTPS (Nginx/Caddy).
3. Cấu hình biến môi trường `APP_ENV=production` (tự động tắt `/docs`, cấm `DEBUG=true`, cấm `CORS_ORIGINS=*` và kiểm tra độ dài khóa bí mật trong `src/app/core/config.py`).

---

## R. Lộ trình phát triển và giới hạn hiện tại

### 1. Đã triển khai hoàn chỉnh (Implemented)
- Luồng khách hàng 6 bước hoàn chỉnh: Chọn rạp → Chọn phim → Chọn suất chiếu → Chọn ghế 3D/2D tĩnh → Xác nhận → Liên hệ đặt vé qua Zalo.
- Tách biệt rõ ràng giữa `StaticCinemaLayout` và `UserSeatSelection`, không gọi API seatmap thời gian thực, không tạo/lưu snapshot và không yêu cầu đăng nhập.
- API Backend cung cấp cấu hình phòng chiếu tĩnh (`/api/v1/room-layouts*`) và đọc danh mục/lịch chiếu CGV (`/api/v1/cinemas`, `/movies`, `/showtimes/*`).
- Hệ thống 3D WebGL với `StaticSeatInstanceBatch`, 3 góc nhìn camera, khôi phục ngữ cảnh WebGL và đồng bộ hai chiều với `Seatmap2D`.
- Cấu hình Zalo tập trung (`zaloConfig.ts`), mã hóa nội dung tin nhắn và cơ chế fallback sao chép nội dung khi thiếu cấu hình hoặc link không tự điền tin nhắn.

### 2. Đã triển khai một phần (In Progress / Partially Implemented)
- **Nạp mesh kiến trúc phòng chiếu `.glb` tùy chỉnh trên trình duyệt:** Backend đã có các endpoint `room_assets` / `room_mappings`, nhưng frontend `ViewerCanvas.tsx` hiện dựng khung phòng chiếu procedural `GrayboxRoom` theo thông số kích thước của `StaticCinemaLayout` chứ chưa tích hợp `GLTFLoader`.

### 3. Dự kiến phát triển (Planned)
- Bổ sung giao diện cấu hình/chỉnh sửa sơ đồ ghế tĩnh chi tiết từng phòng (bao gồm ghế khuyết hoặc lối đi tùy biến theo từng rạp CGV thực tế).
- Tách bundle (`React.lazy()`) cho phân hệ Three.js nhằm giảm kích thước chunk JS ban đầu (~1,08 MB chưa nén).
- Đóng gói Docker, cấu hình `.gitignore` cho `frontend/node_modules/` và thiết lập CI/CD chạy `pytest` + `vitest` + `tsc` + `eslint` tự động.

### 4. Giới hạn nghiệp vụ và kỹ thuật hiện có (Known Limitations)
- **Ghế chọn là vị trí ưu tiên trên sơ đồ tĩnh:** Không thể hiện trạng thái đã bán/còn trống thực tế trên CGV; người cung cấp vé sẽ kiểm tra lại trên CGV sau khi nhận tin nhắn Zalo từ khách.
- **Hỗ trợ điền sẵn tin nhắn Zalo tùy thuộc client/nền tảng Zalo:** Nút mở Zalo luôn đảm bảo mở đúng liên kết đích nếu đã cấu hình, còn việc khung chat có tự động nhận tham số `text` hay không phụ thuộc vào ứng dụng Zalo của người dùng (vì vậy luôn có nút sao chép dự phòng).
- **Mã di sản được giữ lại an toàn:** Các module `src/cgv_mcp/`, một số file service/schema nội bộ cũ (`snapshots`, `quotes`, `booking_requests`) và 9 bản migration Alembic vẫn nằm trong repository để bảo toàn lịch sử schema, nhưng các endpoint cũ đã bị gỡ khỏi `src/app/api/router.py` (trả `404`).

---

## S. Checklist bàn giao dành cho Developer

- [ ] **Clone repository:** Clone thành công kho mã về máy cá nhân.
- [ ] **Cài đặt Backend & Frontend:** Chạy thành công `uv sync` ở root và `npm ci` trong `frontend/`.
- [ ] **Cấu hình môi trường & Zalo:** Tạo `.env` và `frontend/.env`, điền URL/ID Zalo thật cho `VITE_ZALO_CONTACT_URL` / `VITE_ZALO_ID`.
- [ ] **Khởi chạy ứng dụng:** Chạy backend (`uvicorn app.main:app --app-dir src ...`) và frontend (`npm run dev`), kiểm tra `/health` và `/api/v1/room-layouts`.
- [ ] **Kiểm tra luồng 6 bước:** Đi hết từ `/` → `/movies` → `/showtimes` → `/seats` (xoay 3D, đổi qua lại 2D, chọn nhiều ghế) → `/confirm` (xác nhận thông tin, thử nút sao chép & liên hệ Zalo).
- [ ] **Chạy kiểm thử:** Vượt qua `npm test`, `npm run typecheck`, `npm run lint`, `npm run build` trong `frontend/` và `uv run pytest` cho các suite API/unit ở backend.
- [ ] **Nắm vững kiến trúc & ràng buộc:** Hiểu rõ sự tách biệt giữa `StaticCinemaLayout` và `UserSeatSelection`, cách thêm preset phòng mới ở `static_layouts.py`, và nguyên tắc chọn ghế chỉ mang tính ưu tiên (không giữ chỗ/thanh toán tự động trên CGV).

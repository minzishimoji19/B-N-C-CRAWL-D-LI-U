# Codebase Map

## Root

| Path | Responsibility |
|---|---|
| `index.html` | Vietnamese HTML shell, metadata, Google Fonts, root mount |
| `src/main.jsx` | React StrictMode entry point |
| `src/App.jsx` | Five-step booking orchestration and state |
| `src/index.css` | Global CSS/Tailwind layers and visual effects |
| `package.json` | Frontend scripts and dependencies |
| `vite.config.js` | React plugin, port 5173, `/api` proxy, dev image/trailer middleware |
| `scripts/dev-all.mjs` | Starts Vite and `_api_ref` backend |
| `public/` | Logo, posters, textures, GLB assets, room layout JSON |
| `models/` | Additional chair GLB asset |

## Frontend modules

- `src/components/Header.jsx`, `HeroSection.jsx`, `Footer.jsx`: shell and marketing/contact UI.
- `src/components/StepMovie.jsx`: searchable movie selection and poster fallback.
- `src/components/StepCinema.jsx`: cinema search/filter, tags, heat, live format tags.
- `src/components/StepShowtime.jsx`: date pills, showtime grouping, filtering, and API status.
- `src/components/StepSeat3D.jsx`: seat summary/pricing and 3D/2D viewer controls.
- `src/components/StepConfirmZalo.jsx`: KTEA calculation, clipboard, seat verification hook, Zalo launch.
- `src/components/cinema3d/`: Three.js scene, room, camera, seats, models, procedural textures.
- `src/services/cinemaApi.js`: API requests, cache, fallback generation, normalization, room/seat resolution.
- `src/data/cgvNationwideData.js`: static national catalog/showtimes/cities.
- `src/data/mockSeatLayouts.js`: fallback seat geometry/data.
- `src/config/cinemaFormats.js`: standard room specification and real-room conversion.
- `src/config/kteaConfig.js`: partner URL, combos, reference prices.

## Backend reference

`_api_ref/src/app/main.py` is the FastAPI entry point. `api/router.py` registers the active API router set. Catalog/showtime routes call `CGVAdapter` and `CGVNormalizer`. Room layout routes use static layout services. Database-backed snapshots, quotes, booking requests, room registry, assets, and admin services exist in source, but several route modules are not registered in the top-level router.

## Entry points

- Browser: `index.html` → `src/main.jsx` → `src/App.jsx`.
- Frontend dev: `npm run dev` or `npm run dev:all`.
- Backend intended entry: `uvicorn app.main:app --app-dir src --host 127.0.0.1 --port 8000`, wrapped by `_api_ref/run-backend.ps1`.

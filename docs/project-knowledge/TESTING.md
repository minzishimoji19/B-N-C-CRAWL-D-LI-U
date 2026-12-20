# Testing and Verification

## Available commands

Root `package.json` defines only:

- `npm run dev`
- `npm run dev:all`
- `npm run build`
- `npm run preview`

No test, lint, typecheck, coverage, or static-analysis script is defined at root. The root repository has no test files. `_api_friend_check` contains a separate historical/reference test tree, but it is not wired into the root package and was not treated as proof of current root behavior.

## Executed verification

`npm run build` **PASS**. Vite transformed 2,185 modules and emitted `dist/`. It reported a warning that the JavaScript bundle is approximately 1.25 MB minified, above the 500 kB chunk warning threshold.

Backend Python source AST parsing **PASS** for 113 Python files with zero syntax errors. This checks syntax only; it does not import dependencies or execute the app.

Live runtime verification was **NOT COMPLETED**: ports 8000 and 5173 were closed at audit time. The intended backend launcher is also currently blocked by its hard-coded working directory in `_api_ref/run-backend.ps1:1`.

## Quality gaps

- No current unit/integration/E2E tests for the root frontend booking journey.
- No automated WebGL lifecycle, seat interaction, API fallback, or clipboard/Zalo tests.
- No dependency manifest for the Python backend, so reproducible backend test setup is unknown.
- No migration runner or DB test command in the repository snapshot.
- Build passing does not prove live CGV compatibility, 3D asset loading, backend connectivity, or seat correctness.

Set-Location "C:\Users\ktea2\OneDrive\Documents\CGV\WebDatVe3D\_api_ref"
$env:DATABASE_URL="postgresql+asyncpg://postgres:280726@127.0.0.1:5432/cgv_dev"
python -m uvicorn app.main:app --app-dir src --host 127.0.0.1 --port 8000 --workers 1
"""Factory for creating the configured AssetStorageProvider instance."""

from app.core.config import Settings, get_settings
from app.storage.base import AssetStorageProvider
from app.storage.local import LocalStorageProvider


def get_storage_provider(settings: Settings | None = None) -> AssetStorageProvider:
    """Instantiate the configured AssetStorageProvider."""
    cfg = settings or get_settings()
    if cfg.STORAGE_BACKEND == "local":
        return LocalStorageProvider(
            root_dir=cfg.STORAGE_LOCAL_ROOT,
            max_asset_size_bytes=cfg.STORAGE_MAX_ASSET_SIZE_BYTES,
            chunk_size_bytes=cfg.STORAGE_CHUNK_SIZE_BYTES,
            quarantine_subdir=cfg.STORAGE_QUARANTINE_SUBDIR,
        )
    raise ValueError(f"Unsupported STORAGE_BACKEND: {cfg.STORAGE_BACKEND}")

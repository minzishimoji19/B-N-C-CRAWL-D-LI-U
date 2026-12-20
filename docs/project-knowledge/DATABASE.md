# Database Audit

## Evidence and boundary

The root frontend has no database client. `_api_ref` contains SQLAlchemy models and async session management targeting PostgreSQL, but no `alembic/`, migration files, requirements manifest, or database bootstrap script exists in that snapshot. Therefore the model graph is documented, while deployed schema state is **NOT VERIFIED**.

## Tables/entities found

| Table | Model | Role |
|---|---|---|
| `cgv_source_snapshots` | `CGVSourceSnapshotRecord` | Immutable upstream seat/showtime source snapshot |
| `pricing_configs` | `PricingConfigRecord` | Versioned pricing configuration |
| `pricing_snapshots` | `PricingSnapshotRecord` | Pricing result tied to source/config |
| `booking_quotes` | `BookingQuoteRecord` | Customer quote, token hash, expiry/status |
| `booking_requests` | `BookingRequestRecord` | Booking lifecycle and customer contact data |
| `idempotency_records` | `IdempotencyRecord` | Replay protection for booking creation |
| `cinema_rooms` | `CinemaRoomRecord` | Cinema room registry |
| `room_models` | `RoomModelRecord` | Logical 3D model per room |
| `room_model_versions` | `RoomModelVersionRecord` | Versioned model metadata/status |
| `room_seat_anchors` | `RoomSeatAnchorRecord` | 3D anchor points |
| `room_seat_mappings` | `RoomSeatMappingRecord` | CGV seat area-code to 3D anchor mapping |
| `room_model_publications` | `RoomModelPublicationRecord` | Effective published model per room |
| `snapshot_room_contexts` | `SnapshotRoomContextRecord` | Snapshot-to-room resolution context |
| `cgv_room_mappings` | `CGVRoomMappingRecord` | Manual/verified CGV room label mapping |

Evidence: `_api_ref/src/app/db/models/*.py` and especially `room.py:29-627`, `snapshot.py:25-154`, `booking_request.py:29-345`.

## Relationships

```mermaid
erDiagram
  CGV_SOURCE_SNAPSHOTS ||--o| PRICING_SNAPSHOTS : prices
  PRICING_CONFIGS ||--o{ PRICING_SNAPSHOTS : versions
  CGV_SOURCE_SNAPSHOTS ||--o{ BOOKING_QUOTES : sources
  BOOKING_QUOTES ||--o| BOOKING_REQUESTS : accepted_as
  CGV_SOURCE_SNAPSHOTS ||--o{ BOOKING_REQUESTS : sources
  BOOKING_QUOTES ||--o{ IDEMPOTENCY_RECORDS : retries
  BOOKING_REQUESTS ||--o{ IDEMPOTENCY_RECORDS : links
  CINEMA_ROOMS ||--|| ROOM_MODELS : owns
  ROOM_MODELS ||--o{ ROOM_MODEL_VERSIONS : versions
  ROOM_MODEL_VERSIONS ||--o{ ROOM_SEAT_ANCHORS : anchors
  ROOM_MODEL_VERSIONS ||--o{ ROOM_SEAT_MAPPINGS : maps
  CINEMA_ROOMS ||--o{ ROOM_MODEL_PUBLICATIONS : publishes
  ROOM_MODEL_VERSIONS ||--o{ ROOM_MODEL_PUBLICATIONS : published_version
  CGV_SOURCE_SNAPSHOTS ||--o| SNAPSHOT_ROOM_CONTEXTS : resolves
  CINEMA_ROOMS ||--o{ SNAPSHOT_ROOM_CONTEXTS : room
  ROOM_MODEL_VERSIONS ||--o{ SNAPSHOT_ROOM_CONTEXTS : version
  ROOM_MODEL_PUBLICATIONS ||--o{ SNAPSHOT_ROOM_CONTEXTS : publication
  CINEMA_ROOMS ||--o{ CGV_ROOM_MAPPINGS : maps_labels
```

## Data lifecycle and risks

The intended lifecycle is CGV fetch → normalized source snapshot → pricing snapshot → quote → booking request, with room publication/mapping supplying viewer context. The customer frontend currently bypasses this lifecycle for seat selection: it generates a local layout and prices it in `src/services/cinemaApi.js:1729-1761`. Schema migration history and actual constraints in the running database are **UNKNOWN**. PostgreSQL row locking and idempotency logic exist in booking services, but are not reachable from the registered router without further wiring.

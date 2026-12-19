# PRICING ARCHITECTURE REVISION REPORT
## Decoupling CGV Original Pricing from Operator-Defined Selling Prices

**Project:** CGV 3D Booking Assistance Platform  
**Document ID:** ARCH-REV-2026-11-24-01  
**Status:** PROPOSED & READY FOR ARCHITECTURE REVIEW (DESIGN ONLY)  
**Date:** 2026-11-24  
**Author:** Principal System Architect & Lead Frontend/Backend 3D Engineer  

---

## EXECUTIVE SUMMARY

A binding business decision mandates that the CGV 3D Booking Assistance Platform must **not** enforce a predefined global selling-price configuration, nor a mandatory markup formula (neither fixed delta nor percentage). Instead:
1. **CGV original prices** must be captured directly from CGV source data as immutable truth.
2. **Operator selling prices** must be completely operator-defined, flexible, and customized at the quote/order level or managed independently without gating seatmap visualization.
3. The application must display and compare:
   - **CGV Original Price** (VND)
   - **Operator Selling Price** (VND, nullable if unquoted)
   - **Price Difference / Delta** (VND)
   - **Comparison Indicator** (`CHEAPER`, `EQUAL`, `MORE_EXPENSIVE`, or `UNQUOTED`)
4. **Decoupling Snapshot Creation:** Fetching and storing a CGV seatmap snapshot must succeed immediately without requiring an active global pricing configuration (`503 PRICING_CONFIG_UNAVAILABLE` is eliminated).

This report outlines the complete revised domain model, lifecycle separation, database schema ownership, migration path, and frontend/backend integration plan.

---

## 1. REVISED DOMAIN MODEL

The platform domain model is split into four explicit stages with decoupled lifecycles:

```mermaid
flowchart TD
    subgraph S1["1. INVENTORY & AVAILABILITY CAPTURE"]
        CGV["CGV Gateway API"] -->|"Raw Seatmap JSON"| Normalizer["CGV SeatMap Normalizer"]
        Normalizer -->|"NormalizedSeatMap"| SourceSnap["CGVSourceSnapshotRecord<br/>• cgv_source_snapshots<br/>• seat_id, row, col, seat_type<br/>• seat_status (AVAILABLE / SOLD)<br/>• original_price (VND)<br/>• couple_code, combo=2"]
    end

    subgraph S2["2. AUDITORIUM & 3D VIEWING (READ MODEL)"]
        SourceSnap -->|"Snapshot ID"| ViewerService["ViewerService.get_viewer_descriptor()"]
        RoomContext["Room Resolution Service<br/>(3D Graybox / GLTF)"] --> ViewerService
        ViewerService --> ViewerDTO["ViewerDescriptorDTO<br/>• seats[]: original_price (VND)<br/>• is_selectable: (status == AVAILABLE)<br/>• selling_price: Optional[int] (null)"]
        ViewerDTO --> CanvasUI["Frontend 2D/3D Viewer<br/>• Real-time selection<br/>• Visualizes CGV Original Total"]
    end

    subgraph S3["3. OPERATOR QUOTING & NEGOTIATION"]
        CanvasUI -->|"Customer Selects Seats"| SelectionState["Selected Seat IDs<br/>(e.g., A1, A2 or Sweet Box SB_01+SB_02)"]
        SelectionState -->|"Submit Quote Request"| BookingQuote["BookingQuoteRecord<br/>• booking_quotes<br/>• snapshot_id, selected_seats<br/>• cgv_original_total_vnd<br/>• operator_selling_total_vnd<br/>• price_difference_vnd<br/>• comparison_status"]
        Operator["Operator Manual Entry"] -->|"Sets Selling Price<br/>(Per seat / Per pair / Total)"| BookingQuote
    end

    subgraph S4["4. BOOKING ASSISTANCE & FULFILLMENT"]
        BookingQuote -->|"Customer Approves Quote"| BookingRequest["BookingRequestRecord<br/>• booking_requests<br/>• Immutable historical snapshot<br/>• Operator manually books on CGV<br/>• Status: PENDING -> CONFIRMED / CANCELLED"]
    end
```

### Key Domain Entities

1. **`CGVSourceSnapshot` (`cgv_source_snapshots`)**
   - **Role:** Pure objective capture of CGV seatmap layout, seat status (`AVAILABLE`, `BOOKED`, `BLOCKED`), seat types (`NORMAL`, `VIP`, `SWEETBOX`), and CGV original ticket prices.
   - **Independence:** Never depends on operator pricing configs. Created anytime a showtime is queried.
   - **Pricing Attributes:** Each normalized seat records `original_price` (VND), `source_price` (CGV raw combo price), and `source_real_price` (CGV raw single ticket price).

2. **`ViewerDescriptor` (`ViewerDescriptorDTO`)**
   - **Role:** Comprehensive representation for 2D/3D visualization and interaction.
   - **Attributes:**
     - `seats[].original_price: int` (integer VND, always populated from CGV).
     - `seats[].selling_price: Optional[int]` (nullable integer VND; `None` when no operator override is applied).
     - `seats[].is_selectable: bool` (`True` if `seat_status == 'AVAILABLE'`; does *not* require `selling_price is not None`).
     - `comparison_mode: str` (`"CGV_ORIGINAL_ONLY"` | `"OPERATOR_QUOTE_COMPARED"`).

3. **`BookingQuote` (`booking_quotes`)**
   - **Role:** The negotiation and pricing unit between customer and operator.
   - **Attributes:**
     - `quote_id: UUID`
     - `snapshot_id: UUID` (FK to `cgv_source_snapshots.id`)
     - `seat_ids: List[str]`
     - `cgv_original_total_vnd: int`
     - `operator_selling_total_vnd: Optional[int]`
     - `price_difference_vnd: Optional[int]` (`operator_selling_total_vnd - cgv_original_total_vnd`)
     - `comparison_status: str` (`"CHEAPER"`, `"EQUAL"`, `"MORE_EXPENSIVE"`, `"UNQUOTED"`)
     - `quote_status: str` (`"DRAFT"`, `"OFFERED"`, `"ACCEPTED"`, `"EXPIRED"`, `"SUPERSEDED"`)
     - `created_at`, `expires_at`

4. **`BookingRequest` (`booking_requests`)**
   - **Role:** The customer's formal booking request submitted to the operator.
   - **Attributes:**
     - `request_id: UUID`
     - `quote_id: UUID` (FK to `booking_quotes.id`)
     - `final_agreed_price_vnd: int` (immutable locked price)
     - `cgv_source_price_vnd: int` (immutable locked CGV baseline)
     - `request_status: str` (`"PENDING_OPERATOR_VERIFICATION"`, `"PURCHASED_ON_CGV"`, `"FAILED_UNAVAILABLE"`, `"REJECTED"`)
     - `operator_notes: Optional[str]`
     - `created_at`, `updated_at`

---

## 2. CLEAN SEPARATION: CGV SOURCE PRICE VS. OPERATOR SELLING PRICE

| Dimension | CGV Source Pricing | Operator Selling Pricing |
| :--- | :--- | :--- |
| **Origin / Source** | CGV API (`price`, `real_price`, `combo`) | Operator manual decision or quote input |
| **Persistence Location** | `cgv_source_snapshots.source_payload_json` | `booking_quotes` / `booking_requests` |
| **Calculation Formula** | None (Raw ticket price from cinema chain) | Manual input: `Selling Price = InputVND` |
| **Mandatory / Optional** | Mandatory (required for snapshot creation) | Optional (may be `None` during seat selection) |
| **Comparison Metric** | Baseline ($P_{CGV}$) | $\Delta = P_{Op} - P_{CGV}$ |
| **Comparison Semantics** | Benchmark | $\Delta < 0$: **CHEAPER** (Discount)<br/>$\Delta = 0$: **EQUAL**<br/>$\Delta > 0$: **MORE_EXPENSIVE** (Surcharge) |
| **Sweet Box Logic** | CGV returns pair price (e.g. 302,000 VND). Per-seat normalized = 151,000 VND. | Operator quotes per pair (e.g. 280,000 VND) or per seat (140,000 VND). |
| **Coupling Point** | Showtimes & Cinema Auditorium | Customer Seat Selection & Order Checkout |

### Arithmetic Invariants
1. All monetary units are integer Vietnamese Đồng (`VND >= 0`). No fractional or floating-point values are allowed.
2. $\Delta_{VND} = P_{\text{selling}} - P_{\text{cgv}}$:
   - When $P_{\text{selling}} < P_{\text{cgv}}$, $\Delta < 0$, label = `CHEAPER` (Tiết kiệm hơn CGV).
   - When $P_{\text{selling}} = P_{\text{cgv}}$, $\Delta = 0$, label = `EQUAL` (Bằng giá CGV).
   - When $P_{\text{selling}} > P_{\text{cgv}}$, $\Delta > 0$, label = `MORE_EXPENSIVE` (Cao hơn CGV).
   - When $P_{\text{selling}}$ is `None`, $\Delta$ is `None`, label = `UNQUOTED` (Chờ báo giá / Tham khảo giá CGV).

---

## 3. PROPOSED DATABASE OWNERSHIP OF MANUALLY ENTERED PRICES

### Critical Finding on `pricing_configs` & `pricing_snapshots`
The existing `pricing_configs` table enforces:
```sql
CHECK (pricing_model = 'DELTA')
```
with columns `delta_standard_vnd`, `delta_vip_vnd`, and `delta_sweetbox_pair_vnd`.
This architecture assumes an automated, global formula applied across all seats at snapshot generation time. **This directly contradicts the business requirement.**

### Ownership Evaluation

#### Approach A: Retain `pricing_configs` with an "OVERRIDE" or "MANUAL" Model
- *Evaluation:* Inappropriate. Attempting to force individual operator selling prices into a global configuration table causes race conditions across different showtimes, movies, and customer negotiations.

#### Approach B: Move Operator Selling Prices to `booking_quotes` (RECOMMENDED)
- *Rationale:* Selling prices are transaction-specific quotes determined by the operator for a customer's specific seat selection, showtime, or booking request.
- *Schema Design:*

```sql
-- 1. Booking Quotes table
CREATE TABLE booking_quotes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    snapshot_id UUID NOT NULL REFERENCES cgv_source_snapshots(id) ON DELETE RESTRICT,
    customer_session_token VARCHAR(128) NOT NULL,
    seat_ids JSONB NOT NULL, -- ["A1", "A2"] or ["SB_01", "SB_02"]
    cgv_original_total_vnd INTEGER NOT NULL CHECK (cgv_original_total_vnd >= 0),
    operator_selling_total_vnd INTEGER CHECK (operator_selling_total_vnd >= 0), -- NULL if unquoted
    price_difference_vnd INTEGER GENERATED ALWAYS AS (operator_selling_total_vnd - cgv_original_total_vnd) STORED,
    comparison_status VARCHAR(32) NOT NULL DEFAULT 'UNQUOTED', -- CHEAPER, EQUAL, MORE_EXPENSIVE, UNQUOTED
    quote_status VARCHAR(32) NOT NULL DEFAULT 'DRAFT', -- DRAFT, OFFERED, ACCEPTED, EXPIRED, SUPERSEDED
    operator_id UUID NULL,
    operator_notes TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW() + INTERVAL '15 minutes')
);

CREATE INDEX idx_booking_quotes_snapshot ON booking_quotes(snapshot_id);
CREATE INDEX idx_booking_quotes_session ON booking_quotes(customer_session_token);

-- 2. Confirmed Booking Requests table (Immutable Contract)
CREATE TABLE booking_requests (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    quote_id UUID NOT NULL REFERENCES booking_quotes(id) ON DELETE RESTRICT,
    customer_name VARCHAR(255) NOT NULL,
    customer_phone VARCHAR(64) NOT NULL,
    customer_email VARCHAR(255) NULL,
    locked_seat_ids JSONB NOT NULL,
    cgv_original_total_vnd INTEGER NOT NULL CHECK (cgv_original_total_vnd >= 0),
    agreed_selling_total_vnd INTEGER NOT NULL CHECK (agreed_selling_total_vnd >= 0),
    price_difference_vnd INTEGER NOT NULL,
    request_status VARCHAR(64) NOT NULL DEFAULT 'PENDING_OPERATOR_VERIFICATION',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

---

## 4. REQUIRED `SnapshotService` CHANGES

### Current Bottleneck in `src/app/services/snapshots/service.py`
In `SnapshotService.fetch_and_create_snapshot()`:
```python
# Lines 202-237:
pricing_config = await self._pricing_config_repo.get_active_config(session)
if not pricing_config:
    raise PricingConfigNotFoundError("No active pricing configuration found")
pricing_result = self._pricing_service.calculate_seatmap(seat_map=seatmap, config=pricing_config)
# Writes PricingSnapshotRecord...
```
If `pricing_configs` has 0 active records, snapshot creation aborts with HTTP `503 PRICING_CONFIG_UNAVAILABLE`. This halts all viewer operations and catalog browsing.

### Decoupling Plan
1. **Remove the Mandatory Pricing Config Requirement:**
   - `SnapshotService` must fetch the CGV seatmap, normalize it, resolve the 3D room, and save the `CGVSourceSnapshotRecord`.
   - `pricing_snapshots` creation becomes:
     - **Mode 1 (Default / Baseline):** If no active global delta config exists, create a baseline `PricingSnapshotRecord` with `pricing_model = 'ORIGINAL_PASS_THROUGH'`, setting `selling_price = original_price` (or `None`), and `delta = 0`.
     - **Mode 2 (Decoupled):** Make `pricing_snapshots` completely optional on `SnapshotBundle`.
2. **Viewer DTO Generation (`ViewerService`):**
   - `ViewerService.get_viewer_descriptor(snapshot_id)` reads `CGVSourceSnapshotRecord`.
   - `seat.original_price` is populated directly from the normalized seat in `source_payload_json`.
   - `seat.selling_price` is `Optional[int] = None` (or equal to `original_price` if pass-through mode is chosen).
   - `seat.is_selectable = (seat.seat_status == 'AVAILABLE' and seat.original_price is not None)`.
   - **Result:** The viewer renders 100% functional 2D and 3D seatmaps with CGV original prices even when zero operator selling prices or pricing configs exist.

---

## 5. SWEET BOX HANDLING

Sweet Box seats represent coupled physical double seats (`combo = 2`, identical `couple_code`). The business rules must guarantee:

### 1. CGV Source Ingestion Semantics
- CGV API returns:
  - `price = 302000` (the combined pair price).
  - `real_price = 151000` (the per-seat adult price).
  - `combo = 2`.
- Normalizer (`Rule E`) correctly stores:
  - `original_price = 151000` (per-seat price for inventory consistency).
  - `source_price = 302000` (raw pair price).
  - `source_real_price = 151000`.

### 2. Operator Quoting Semantics
- Operators naturally think of Sweet Box in **pair prices** (e.g., "Selling this Sweet Box for 280,000 VND").
- The operator entry UI must allow the operator to enter:
  - **Pair Selling Price:** e.g., 280,000 VND for the pair.
  - The system automatically allocates 140,000 VND per seat for audit records.
- **Non-Doubling Guarantee:**
  - Selecting a Sweet Box pair selects both seats atomically (e.g. `SB_01` + `SB_02`).
  - Total CGV original price for the pair $= 151,000 + 151,000 = 302,000 \text{ VND}$ (or directly `source_price`).
  - Total Operator selling price for the pair $= 140,000 + 140,000 = 280,000 \text{ VND}$.
  - Price Difference $= 280,000 - 302,000 = -22,000 \text{ VND}$ (`CHEAPER`).
  - The calculation arithmetic must never double-count the pair price as $302,000 \times 2$.

---

## 6. HISTORICAL DATA COMPATIBILITY & IMMUTABILITY

1. **Existing Snapshots in `pricing_snapshots`:**
   - Historical snapshots recorded with `pricing_model = 'DELTA'` must remain untouched and read-only.
   - Any query to historical snapshots continues to parse their existing `priced_seatmap_json`.
2. **Confirmed Bookings Immutability:**
   - Once a booking request is submitted and accepted, the `agreed_selling_total_vnd`, `cgv_original_total_vnd`, and `price_difference_vnd` are written to `booking_requests`.
   - These values are immutable database records. Subsequent changes by an operator or shifts in CGV ticket prices will never alter past confirmed bookings.

---

## 7. MINIMAL MIGRATION PROPOSAL

To maintain clean backward compatibility with zero breaking changes to existing tables:

### Migration 0007: Support Nullable / Decoupled Pricing and Add Booking Quotes

```python
"""add_booking_quotes_and_decouple_pricing_snapshots

Revision ID: 0007_decouple_pricing_and_add_quotes
Revises: 0006_add_resolution_provenance_to_snapshot_room_contexts
Create Date: 2026-11-24
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

def upgrade() -> None:
    # 1. Relax CHECK constraint on pricing_snapshots to allow 'ORIGINAL_PASS_THROUGH' and 'MANUAL_QUOTE'
    op.drop_constraint('chk_pricing_model_valid', 'pricing_snapshots', type_='check')
    op.create_check_constraint(
        'chk_pricing_model_valid',
        'pricing_snapshots',
        "pricing_model IN ('DELTA', 'ORIGINAL_PASS_THROUGH', 'MANUAL_QUOTE', 'NONE')"
    )
    
    # 2. Make pricing_version in pricing_snapshots nullable (so snapshots don't require pricing_configs)
    op.alter_column('pricing_snapshots', 'pricing_version', nullable=True)
    
    # 3. Create booking_quotes table
    op.create_table(
        'booking_quotes',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text('gen_random_uuid()')),
        sa.Column('snapshot_id', postgresql.UUID(as_uuid=True), sa.ForeignKey('cgv_source_snapshots.id', ondelete='RESTRICT'), nullable=False),
        sa.Column('customer_session_token', sa.String(128), nullable=False),
        sa.Column('seat_ids', postgresql.JSONB, nullable=False),
        sa.Column('cgv_original_total_vnd', sa.Integer(), nullable=False),
        sa.Column('operator_selling_total_vnd', sa.Integer(), nullable=True),
        sa.Column('comparison_status', sa.String(32), nullable=False, server_default='UNQUOTED'),
        sa.Column('quote_status', sa.String(32), nullable=False, server_default='DRAFT'),
        sa.Column('operator_id', postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column('operator_notes', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False)
    )
    op.create_index('idx_booking_quotes_snapshot', 'booking_quotes', ['snapshot_id'])
    op.create_index('idx_booking_quotes_session', 'booking_quotes', ['customer_session_token'])

def downgrade() -> None:
    op.drop_table('booking_quotes')
    op.alter_column('pricing_snapshots', 'pricing_version', nullable=False)
    op.drop_constraint('chk_pricing_model_valid', 'pricing_snapshots', type_='check')
    op.create_check_constraint(
        'chk_pricing_model_valid',
        'pricing_snapshots',
        "pricing_model = 'DELTA'"
    )
```

---

## 8. API AND FRONTEND CHANGES

### Backend DTO Updates

#### `ViewerSeatDTO` (`src/app/schemas/viewer.py`)
```python
class ViewerSeatDTO(BaseModel):
    seat_id: str
    row_name: str
    col_idx: int
    seat_type: SeatType
    seat_status: SeatStatus
    original_price: Optional[int] = Field(None, ge=0, description="CGV original ticket price in VND")
    selling_price: Optional[int] = Field(None, ge=0, description="Operator quoted selling price in VND")
    price_difference: Optional[int] = Field(None, description="selling_price - original_price in VND")
    comparison_label: Optional[Literal["CHEAPER", "EQUAL", "MORE_EXPENSIVE", "UNQUOTED"]] = None
    is_selectable: bool
    coordinates: ViewerCoordinatesDTO
    couple_code: Optional[str] = None
```

#### New Endpoint: Quote Management (`/api/v1/quotes`)
- `POST /api/v1/quotes` &rarr; Customer or frontend initiates a quote with selected seats. Returns `cgv_original_total_vnd`.
- `PATCH /api/v1/quotes/{quote_id}` &rarr; Operator sets `operator_selling_total_vnd`.
- `GET /api/v1/quotes/{quote_id}` &rarr; Returns full comparison:
  ```json
  {
    "quote_id": "7b8f9e21-...",
    "snapshot_id": "3a1b...",
    "selected_seats": ["H05", "H06"],
    "cgv_original_total_vnd": 220000,
    "operator_selling_total_vnd": 200000,
    "price_difference_vnd": -20000,
    "comparison_status": "CHEAPER",
    "comparison_message": "Tiết kiệm 20.000 ₫ so với giá CGV"
  }
  ```

### Frontend UI Updates

1. **Viewer Header & Legend:**
   - Display CGV Original Price baseline indicator.
   - Legend shows standard CGV seat types (`Thường`, `VIP`, `Sweetbox`).
2. **Floating Selection Summary Panel (`BookingBar`):**
   - Shows selected seats list.
   - Shows **Giá gốc CGV:** `X ₫`.
   - If Operator Quote is available:
     - Shows **Giá thanh toán:** `Y ₫`.
     - Displays badge:
       - 🟢 **Tiết kiệm `|X - Y| ₫`** (if `Y < X`)
       - ⚪ **Bằng giá CGV** (if `Y == X`)
       - 🔴 **Phụ thu `|Y - X| ₫`** (if `Y > X`)
   - If Operator Quote is pending:
     - Shows **"Chờ báo giá từ tư vấn viên"** with "Gửi yêu cầu đặt vé".
3. **Operator Control / Quote Modal (For Operators):**
   - Allows operator to type exact selling price or discount directly when assisting the customer.

---

## 9. REQUIRED TEST MATRIX

### Backend Test Matrix (`pytest`)
1. **`test_snapshot_creation_without_pricing_config`**: Verify creating a snapshot succeeds when `pricing_configs` table is completely empty (no `503` error).
2. **`test_viewer_descriptor_cgv_original_prices`**: Verify all seats have `original_price` matching CGV payload and `is_selectable = True` for `AVAILABLE` seats.
3. **`test_quote_price_difference_arithmetic`**:
   - Operator price 90,000 VND vs CGV 110,000 VND &rarr; $\Delta = -20,000$, `CHEAPER`.
   - Operator price 110,000 VND vs CGV 110,000 VND &rarr; $\Delta = 0$, `EQUAL`.
   - Operator price 130,000 VND vs CGV 110,000 VND &rarr; $\Delta = +20,000$, `MORE_EXPENSIVE`.
4. **`test_sweetbox_pair_quote_calculation`**: Verify quoting a Sweet Box pair does not double-count prices.
5. **`test_historical_delta_snapshots_remain_readable`**: Ensure existing snapshots with `pricing_model = 'DELTA'` continue to load seamlessly.

### Frontend Test Matrix (`vitest`)
1. **`ViewerSelectionSummary.test.tsx`**:
   - Renders CGV Original Price correctly when `selling_price` is null.
   - Renders comparison badge when operator quote is provided.
2. **`selectionRules.test.ts`**:
   - Computes integer sums for CGV original price and operator price.
   - Evaluates Sweet Box pairs atomically with pair pricing.
3. **`BookingQuoteModal.test.tsx`**:
   - Tests operator input form validation (disallows negative numbers or non-integers).

---

## 10. REMAINING BUSINESS DECISIONS FOR THE OWNER

Before implementation starts, the business owner should clarify the following 3 operational preferences:

1. **Default Customer Experience When No Operator Is Present:**
   - *Option A (Direct Display):* Customer immediately sees CGV Original Price as the benchmark and can submit a "Request Booking" for the operator to confirm and offer a discount/price.
   - *Option B (Pass-through Default):* By default, the selling price equals the CGV Original Price ($\Delta = 0$) until an operator applies an explicit discount or surcharge.
2. **Quote Expiration Window:**
   - What should be the default validity of an operator's customized price quote? (Recommended: 15 minutes, matching CGV seat-hold urgency).
3. **Operator Authorization:**
   - Can any operator enter an arbitrary discount, or should there be a minimum price floor (e.g., selling price cannot be below 50% of CGV price without manager approval)?

---

## CONCLUSION & RECOMMENDATION

The proposed architecture cleanly decouples CGV inventory ingestion from operator pricing decisions. By removing the hard dependency on `pricing_configs` from `SnapshotService`, seatmap snapshot creation and 3D viewer rendering are completely unblocked. Operator selling prices and comparisons are housed naturally in the quoting and booking request domain where they belong.

**Next Step:** Awaiting business owner review and approval of this architecture document prior to executing database migrations and code changes.

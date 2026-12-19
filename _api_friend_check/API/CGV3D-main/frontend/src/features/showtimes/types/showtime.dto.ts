/**
 * Exact TypeScript DTO contracts matching backend `ShowtimeSchema` in `src/app/schemas/catalog.py`.
 */

import type { ApiEnvelopeDto } from "../../../lib/api/apiClient";

export interface ShowtimeDto {
  readonly session_id: string;
  readonly cinema_id: string;
  readonly cinema_name: string | null;
  readonly city: string | null;
  readonly movie_id: string | null;
  readonly movie_sku: string | null;
  readonly movie_title: string | null;
  readonly show_date: string;
  readonly start_time: string;
  readonly end_time: string;
  readonly room_name: string;
  readonly theater: string;
  readonly format_name: string;
  readonly language_code: string;
  readonly cinema_type: string;
  readonly showing_type: string;
  readonly remaining_seats: number;
  readonly is_booking: boolean;
  readonly showing_date_time: string;
}

export interface ShowtimeListDataDto {
  readonly items: readonly ShowtimeDto[];
  readonly total: number;
  readonly query_date: string;
}

export type ShowtimeListApiResponseDto = ApiEnvelopeDto<ShowtimeListDataDto>;

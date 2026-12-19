/**
 * Exact TypeScript DTO contracts matching backend `src/app/schemas/catalog.py`.
 */

import type { ApiEnvelopeDto } from "../../../lib/api/apiClient";

export interface CinemaSpecialDto {
  readonly id: number;
  readonly code: string;
  readonly title: string | null;
  readonly small_image: string;
  readonly main_image: string;
}

export interface CinemaDto {
  readonly cinema_id: string;
  readonly cinema_code: string;
  readonly cinema_name: string;
  readonly address: string;
  readonly city: string;
  readonly latitude: string;
  readonly longitude: string;
  readonly is_gerp: boolean;
  readonly specials: readonly CinemaSpecialDto[];
}

export interface CinemaListDataDto {
  readonly items: readonly CinemaDto[];
  readonly total: number;
}

export type CinemaListApiResponseDto = ApiEnvelopeDto<CinemaListDataDto>;

export interface MovieDto {
  readonly movie_id: string;
  readonly sku: string;
  readonly title: string;
  readonly thumbnail: string;
  readonly release_date: string | null;
  readonly trailer: string | null;
  readonly category_id: number;
  readonly category: string;
  readonly rating_code: string;
  readonly rating_icon: string;
  readonly duration_minutes: number;
  readonly is_booking: boolean;
  readonly is_sneakshow: boolean;
  readonly is_new: boolean;
  readonly showing_date: string;
  readonly codes: string;
}

export interface MovieListDataDto {
  readonly items: readonly MovieDto[];
  readonly total: number;
}

export type MovieListApiResponseDto = ApiEnvelopeDto<MovieListDataDto>;

export interface CatalogErrorState {
  readonly message: string;
  readonly code: string;
  readonly requestId: string | null;
}

export type CatalogResourceState<T> =
  | { readonly status: "loading" }
  | {
      readonly status: "loaded";
      readonly items: readonly T[];
      readonly requestId: string;
    }
  | {
      readonly status: "error";
      readonly error: CatalogErrorState;
    };


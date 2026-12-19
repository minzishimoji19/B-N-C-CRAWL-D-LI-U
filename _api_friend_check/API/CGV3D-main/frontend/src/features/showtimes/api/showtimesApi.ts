/**
 * Typed API endpoint functions for CGV showtime schedule endpoints:
 * - GET `/api/v1/showtimes/by-cinema/{cinema_id}?date=YYYY-MM-DD`
 * - GET `/api/v1/showtimes/by-movie/{movie_sku}?date=YYYY-MM-DD`
 *
 * NOTE: Showtime queries never create seatmap snapshots or call the viewer API.
 */

import {
  apiClient,
  type ApiClient,
  type ApiRequestOptions,
  type ApiSuccessResult,
} from "../../../lib/api/apiClient";
import type { ShowtimeListDataDto } from "../types/showtime.dto";

export interface ShowtimeEndpointOptions extends ApiRequestOptions {
  readonly client?: ApiClient | undefined;
}

export async function fetchShowtimesByCinema(
  cinemaId: string,
  date: string,
  options?: ShowtimeEndpointOptions,
): Promise<ApiSuccessResult<ShowtimeListDataDto>> {
  const cleanId = encodeURIComponent(cinemaId.trim());
  const client = options?.client ?? apiClient;
  return client.get<ShowtimeListDataDto>(
    `/api/v1/showtimes/by-cinema/${cleanId}`,
    {
      ...options,
      query: {
        ...options?.query,
        date: date.trim(),
      },
    },
  );
}

export async function fetchShowtimesByMovie(
  movieSku: string,
  date: string,
  options?: ShowtimeEndpointOptions,
): Promise<ApiSuccessResult<ShowtimeListDataDto>> {
  const cleanSku = encodeURIComponent(movieSku.trim());
  const client = options?.client ?? apiClient;
  return client.get<ShowtimeListDataDto>(
    `/api/v1/showtimes/by-movie/${cleanSku}`,
    {
      ...options,
      query: {
        ...options?.query,
        date: date.trim(),
      },
    },
  );
}

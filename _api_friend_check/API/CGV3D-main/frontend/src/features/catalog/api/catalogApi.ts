/**
 * Typed API endpoint functions for CGV catalog endpoints:
 * - GET `/api/v1/cinemas`
 * - GET `/api/v1/movies`
 *
 * NOTE: Catalog browsing functions never create seatmap snapshots or call the viewer API.
 */

import {
  apiClient,
  type ApiClient,
  type ApiRequestOptions,
  type ApiSuccessResult,
} from "../../../lib/api/apiClient";
import type {
  CinemaListDataDto,
  MovieListDataDto,
} from "../types/catalog.dto";

export interface CatalogEndpointOptions extends ApiRequestOptions {
  readonly client?: ApiClient | undefined;
}

export async function fetchCinemas(
  options?: CatalogEndpointOptions,
): Promise<ApiSuccessResult<CinemaListDataDto>> {
  const client = options?.client ?? apiClient;
  return client.get<CinemaListDataDto>("/api/v1/cinemas", options);
}

export async function fetchMovies(
  options?: CatalogEndpointOptions,
): Promise<ApiSuccessResult<MovieListDataDto>> {
  const client = options?.client ?? apiClient;
  return client.get<MovieListDataDto>("/api/v1/movies", options);
}

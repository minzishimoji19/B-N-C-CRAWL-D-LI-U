import { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiClientError,
  isAbortError,
  type ApiClient,
} from "../../../lib/api/apiClient";
import { fetchCinemas, fetchMovies } from "../api/catalogApi";
import type {
  CatalogResourceState,
  CinemaDto,
  MovieDto,
} from "../types/catalog.dto";

export interface UseCatalogResourcesOptions {
  readonly enabled: boolean;
  readonly apiClient?: ApiClient | undefined;
}

export interface UseCatalogResourcesResult {
  readonly cinemasState: CatalogResourceState<CinemaDto>;
  readonly moviesState: CatalogResourceState<MovieDto>;
  readonly retryCinemas: () => void;
  readonly retryMovies: () => void;
  readonly cancelCatalogRequests: () => void;
}

/**
 * Manages Cinema and Movie catalog loading with:
 * - Per-request `AbortController` ownership and unmount cleanup.
 * - React 18 `<StrictMode>` mount -> cleanup -> remount resilience (never blocks remount fetch if initial pass was aborted).
 * - Monotonic sequence counters so stale responses never overwrite newer catalog state.
 * - Safe `AbortError` handling that never leaves the UI stuck in `"loading"` when an active request is cancelled while mounted.
 */
export function useCatalogResources({
  enabled,
  apiClient,
}: UseCatalogResourcesOptions): UseCatalogResourcesResult {
  const [cinemasState, setCinemasState] = useState<
    CatalogResourceState<CinemaDto>
  >({ status: "loading" });
  const [moviesState, setMoviesState] = useState<
    CatalogResourceState<MovieDto>
  >({ status: "loading" });

  const isMountedRef = useRef<boolean>(false);
  const cinemasSeqRef = useRef<number>(0);
  const moviesSeqRef = useRef<number>(0);
  const cinemasAbortRef = useRef<AbortController | null>(null);
  const moviesAbortRef = useRef<AbortController | null>(null);
  const cinemasCompletedRef = useRef<boolean>(false);
  const moviesCompletedRef = useRef<boolean>(false);
  const lastApiClientRef = useRef<ApiClient | undefined>(apiClient);

  if (lastApiClientRef.current !== apiClient) {
    lastApiClientRef.current = apiClient;
    cinemasCompletedRef.current = false;
    moviesCompletedRef.current = false;
  }

  const startCinemasLoad = useCallback(() => {
    const previousController = cinemasAbortRef.current;
    const seq = ++cinemasSeqRef.current;
    previousController?.abort();

    const controller = new AbortController();
    cinemasAbortRef.current = controller;
    setCinemasState({ status: "loading" });

    fetchCinemas({ client: apiClient, signal: controller.signal })
      .then((res) => {
        if (
          !isMountedRef.current ||
          seq !== cinemasSeqRef.current ||
          controller.signal.aborted
        ) {
          return;
        }
        cinemasCompletedRef.current = true;
        cinemasAbortRef.current = null;
        setCinemasState({
          status: "loaded",
          items: res.data.items,
          requestId: res.requestId,
        });
      })
      .catch((err: unknown) => {
        if (!isMountedRef.current || seq !== cinemasSeqRef.current) {
          return;
        }
        cinemasAbortRef.current = null;

        if (isAbortError(err, controller.signal)) {
          setCinemasState({
            status: "error",
            error: {
              message: "Cinema catalog request was cancelled. Please retry.",
              code: "REQUEST_CANCELLED",
              requestId: null,
            },
          });
          return;
        }

        if (err instanceof ApiClientError) {
          setCinemasState({
            status: "error",
            error: {
              message: err.message,
              code: err.code,
              requestId: err.requestId,
            },
          });
        } else {
          setCinemasState({
            status: "error",
            error: {
              message:
                err instanceof Error
                  ? err.message
                  : "Failed to load cinema catalog.",
              code: "UNKNOWN_ERROR",
              requestId: null,
            },
          });
        }
      });
  }, [apiClient]);

  const startMoviesLoad = useCallback(() => {
    const previousController = moviesAbortRef.current;
    const seq = ++moviesSeqRef.current;
    previousController?.abort();

    const controller = new AbortController();
    moviesAbortRef.current = controller;
    setMoviesState({ status: "loading" });

    fetchMovies({ client: apiClient, signal: controller.signal })
      .then((res) => {
        if (
          !isMountedRef.current ||
          seq !== moviesSeqRef.current ||
          controller.signal.aborted
        ) {
          return;
        }
        moviesCompletedRef.current = true;
        moviesAbortRef.current = null;
        setMoviesState({
          status: "loaded",
          items: res.data.items,
          requestId: res.requestId,
        });
      })
      .catch((err: unknown) => {
        if (!isMountedRef.current || seq !== moviesSeqRef.current) {
          return;
        }
        moviesAbortRef.current = null;

        if (isAbortError(err, controller.signal)) {
          setMoviesState({
            status: "error",
            error: {
              message: "Movie catalog request was cancelled. Please retry.",
              code: "REQUEST_CANCELLED",
              requestId: null,
            },
          });
          return;
        }

        if (err instanceof ApiClientError) {
          setMoviesState({
            status: "error",
            error: {
              message: err.message,
              code: err.code,
              requestId: err.requestId,
            },
          });
        } else {
          setMoviesState({
            status: "error",
            error: {
              message:
                err instanceof Error
                  ? err.message
                  : "Failed to load movie catalog.",
              code: "UNKNOWN_ERROR",
              requestId: null,
            },
          });
        }
      });
  }, [apiClient]);

  const cancelCatalogRequests = useCallback(() => {
    cinemasAbortRef.current?.abort();
    moviesAbortRef.current?.abort();
  }, []);

  // Track mount lifecycle and abort in-flight requests on unmount (including StrictMode simulated unmount)
  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      cinemasAbortRef.current?.abort();
      cinemasAbortRef.current = null;
      moviesAbortRef.current?.abort();
      moviesAbortRef.current = null;
    };
  }, []);

  // Trigger initial/remount catalog load whenever `enabled` is true and catalog has not yet completed
  useEffect(() => {
    if (!enabled) {
      return;
    }
    if (!cinemasCompletedRef.current && cinemasAbortRef.current === null) {
      startCinemasLoad();
    }
    if (!moviesCompletedRef.current && moviesAbortRef.current === null) {
      startMoviesLoad();
    }
  }, [enabled, startCinemasLoad, startMoviesLoad]);

  return {
    cinemasState,
    moviesState,
    retryCinemas: startCinemasLoad,
    retryMovies: startMoviesLoad,
    cancelCatalogRequests,
  };
}

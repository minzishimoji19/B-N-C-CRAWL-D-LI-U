/**
 * React hook subscribing to a `ViewerStore` instance using React 18's `useSyncExternalStore`.
 */

import { useSyncExternalStore } from "react";
import {
  viewerStore,
  type ViewerStore,
  type ViewerStoreState,
} from "../store/viewerStore";

export function useViewerStore<T = ViewerStoreState>(
  selector: (state: ViewerStoreState) => T = (s) => s as unknown as T,
  store: ViewerStore = viewerStore,
): T {
  return useSyncExternalStore(
    store.subscribe,
    () => selector(store.getState()),
    () => selector(store.getState()),
  );
}

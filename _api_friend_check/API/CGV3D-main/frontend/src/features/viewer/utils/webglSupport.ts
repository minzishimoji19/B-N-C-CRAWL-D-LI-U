/**
 * Utility for cached WebGL capability detection.
 * Prevents WebGL context exhaustion caused by repeated probing during component renders.
 */

let cachedWebGLSupport: boolean | null = null;

/**
 * Detect WebGL capability once and cache the result.
 * Explicitly releases probe contexts via `WEBGL_lose_context` to prevent context leak warnings.
 */
export function detectWebGLSupport(): boolean {
  if (cachedWebGLSupport !== null) {
    return cachedWebGLSupport;
  }
  if (typeof window === "undefined" || typeof document === "undefined") {
    return false;
  }
  if (
    typeof navigator !== "undefined" &&
    typeof navigator.userAgent === "string" &&
    /jsdom/i.test(navigator.userAgent)
  ) {
    cachedWebGLSupport = false;
    return false;
  }
  try {
    const canvas = document.createElement("canvas");
    const gl =
      canvas.getContext("webgl2") ??
      canvas.getContext("webgl") ??
      canvas.getContext("experimental-webgl");
    const supported = Boolean(gl);
    if (gl && "getExtension" in gl && typeof gl.getExtension === "function") {
      const ext = (gl as WebGLRenderingContext).getExtension("WEBGL_lose_context");
      ext?.loseContext();
    }
    cachedWebGLSupport = supported;
    return supported;
  } catch {
    cachedWebGLSupport = false;
    return false;
  }
}

/** Reset cached WebGL capability for test isolation. */
export function resetWebGLSupportCacheForTesting(): void {
  cachedWebGLSupport = null;
}

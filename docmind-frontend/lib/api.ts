/**
 * Axios client for the DocMind backend.
 *
 * Cookie semantics
 * ----------------
 * The backend sets two httpOnly cookies on /auth/login (and /auth/register):
 *   - access  (scoped to /, ~30 min)
 *   - refresh (scoped to /auth, ~7 days)
 *
 * Because they're httpOnly, JS cannot read them. We rely on the browser to
 * round-trip them automatically — `withCredentials: true` is essential, both
 * here and in the backend's CORS config.
 *
 * Refresh strategy
 * ----------------
 * A single response interceptor catches 401s, calls /auth/refresh exactly once
 * (the backend rotates the refresh cookie), and retries the original request.
 * Concurrent 401s share one in-flight refresh via `refreshPromise` so we don't
 * stampede the rotation endpoint and invalidate ourselves.
 */
import axios, {
  AxiosError,
  AxiosInstance,
  AxiosRequestConfig,
  InternalAxiosRequestConfig,
} from "axios";

const API_URL =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export const api: AxiosInstance = axios.create({
  baseURL: API_URL,
  withCredentials: true,
});

type Retried = InternalAxiosRequestConfig & { _retried?: boolean };

let refreshPromise: Promise<void> | null = null;

async function doRefresh(): Promise<void> {
  if (!refreshPromise) {
    refreshPromise = axios
      .post(
        `${API_URL}/auth/refresh`,
        {},
        { withCredentials: true },
      )
      .then(() => undefined)
      .finally(() => {
        // Clear the slot AFTER the call settles, so concurrent waiters that
        // arrived during the in-flight refresh all reuse this attempt; the
        // NEXT 401 (long after) gets a fresh attempt.
        setTimeout(() => {
          refreshPromise = null;
        }, 0);
      });
  }
  return refreshPromise;
}

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const original = error.config as Retried | undefined;
    if (!original || original._retried) {
      return Promise.reject(error);
    }
    if (error.response?.status !== 401) {
      return Promise.reject(error);
    }
    // Don't try to refresh against auth endpoints themselves — recursion.
    const url = original.url ?? "";
    if (
      url.includes("/auth/login") ||
      url.includes("/auth/register") ||
      url.includes("/auth/refresh") ||
      url.includes("/auth/logout")
    ) {
      return Promise.reject(error);
    }

    original._retried = true;
    try {
      await doRefresh();
    } catch {
      // Refresh failed — caller should redirect to /login.
      return Promise.reject(error);
    }
    return api(original);
  },
);

/** Convenience for one-off requests that should bypass the interceptor's retry. */
export async function rawRequest<T>(
  config: AxiosRequestConfig,
): Promise<T> {
  const response = await axios.request<T>({
    baseURL: API_URL,
    withCredentials: true,
    ...config,
  });
  return response.data;
}

/**
 * Auth helpers — thin wrappers around /auth/* that the UI calls directly.
 *
 * Note: we deliberately do NOT cache the user in module scope. The cookies are
 * httpOnly so we can't introspect them; the source of truth is /auth/me and
 * each component fetches it via SWR-style hooks (lib/hooks) or a Server
 * Component data load. This keeps the auth state honest across tabs/devices
 * after token_version bumps.
 */
import { api } from "./api";

export interface User {
  id: string;
  email: string;
  full_name: string | null;
  plan: "free" | "pro";
  subscription_status:
    | "active"
    | "inactive"
    | "past_due"
    | "cancelled";
  created_at: string;
}

export async function register(
  email: string,
  password: string,
  full_name?: string,
): Promise<User> {
  const { data } = await api.post<User>("/auth/register", {
    email,
    password,
    full_name: full_name || null,
  });
  return data;
}

export async function login(
  email: string,
  password: string,
): Promise<User> {
  const { data } = await api.post<User>("/auth/login", {
    email,
    password,
  });
  return data;
}

export async function logout(): Promise<void> {
  await api.post("/auth/logout");
}

export async function me(): Promise<User | null> {
  try {
    const { data } = await api.get<User>("/auth/me");
    return data;
  } catch {
    return null;
  }
}

/** Tiny error helper — extracts a sensible message from an axios error. */
export function authError(err: unknown): string {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const detail = (err as any)?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) {
    return String(detail.message);
  }
  return "Something went wrong. Please try again.";
}

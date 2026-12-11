// Thin client for the FastAPI service. Every unsafe request carries the CSRF header the API requires.

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function describe(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail))
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = (d.loc ?? []).filter((p) => p !== "body").join(".");
        return field ? `${field}: ${d.msg}` : d.msg ?? "";
      })
      .join("; ");
  if (detail && typeof detail === "object" && "reason" in detail) return String((detail as { reason: unknown }).reason);
  return "Request failed";
}

const FRIENDLY: Record<string, string> = {
  LOGIN_BAD_CREDENTIALS: "Email or password is incorrect, or the email address has not been verified yet.",
  LOGIN_USER_NOT_VERIFIED: "Verify your email address before signing in.",
  REGISTER_USER_ALREADY_EXISTS: "An account with this email address already exists.",
  VERIFY_USER_BAD_TOKEN: "This verification link is invalid or has expired.",
  VERIFY_USER_ALREADY_VERIFIED: "This email address is already verified. You can sign in.",
  RESET_PASSWORD_BAD_TOKEN: "This reset link is invalid, expired or already used.",
};

export async function api<T = unknown>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, headers, ...rest } = init;
  const h = new Headers(headers);
  h.set("X-CSRF-Protection", "1");
  let body = rest.body;
  if (json !== undefined) {
    h.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }
  const res = await fetch(path, { credentials: "same-origin", ...rest, headers: h, body });
  if (!res.ok) {
    let message = `${res.status} ${res.statusText}`;
    try {
      const data = await res.json();
      const text = describe(data.detail);
      message = FRIENDLY[text] ?? text;
    } catch {
      /* not JSON */
    }
    if (res.status === 429) message = "Too many attempts. Please wait a minute and try again.";
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("json") ? res.json() : res.text()) as Promise<T>;
}

export function qs(params: Record<string, string | string[] | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v == null || v === "") continue;
    for (const item of Array.isArray(v) ? v : [v]) p.append(k, item);
  }
  const s = p.toString();
  return s ? `?${s}` : "";
}

export type Role = "owner" | "admin" | "analyst" | "viewer";
export const ROLE_RANK: Record<Role, number> = { viewer: 0, analyst: 1, admin: 2, owner: 3 };
export const atLeast = (role: Role | undefined, min: Role) => role != null && ROLE_RANK[role] >= ROLE_RANK[min];

export interface Me { id: string; email: string; full_name: string; is_verified: boolean }
export interface Org { id: string; name: string; plan: string; role: Role; created_at: string }
export interface Workspace {
  id: string; name: string; source_format: "snapshot" | "event_log"; mapping: MappingProfile | null;
  sla_mode: "source" | "targets"; sla_targets_hours: Record<string, number>; retention_days: number | null;
  is_sample: boolean; attribution: string | null; created_at: string; last_refreshed_at: string | null; has_data: boolean;
}
export interface MappingProfile {
  columns: Record<string, string>; timestamp_format: string; null_tokens: string[];
  priority_values: Record<string, number>; state_values: Record<string, string>;
}
export interface Suggestion {
  profile_draft: MappingProfile; unmapped_columns: string[]; missing_required: string[];
  timestamp_parse_share: number; timestamp_format_ambiguous: boolean;
  priority_values_unmapped: string[]; state_values_unmapped: string[]; sample_rows: Record<string, string>[];
}
export interface Upload {
  id: string; filename: string; sha256: string; size_bytes: number; status: string; rows_read: number | null;
  rows_loaded: number | null; rows_quarantined: number | null; detail: string | null; created_at: string;
  processed_at: string | null; original_deleted_at: string | null;
}
export interface Job {
  id: string; kind: string; upload_id: string | null; status: string; created_at: string;
  started_at: string | null; finished_at: string | null; error: string | null;
}

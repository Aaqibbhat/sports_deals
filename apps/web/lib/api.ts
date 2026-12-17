const BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";

export type User = { email: string; name: string; role: string };

export function token(): string {
  if (typeof window === "undefined") return "";
  return localStorage.getItem("sports_token") || "";
}

export function currentUser(): User | null {
  if (typeof window === "undefined") return null;
  const raw = localStorage.getItem("sports_user");
  return raw ? (JSON.parse(raw) as User) : null;
}

export async function api<T>(
  path: string,
  options: RequestInit = {},
): Promise<T> {
  const headers = new Headers(options.headers);
  const saved = token();
  if (saved) headers.set("Authorization", `Bearer ${saved}`);
  if (options.body) headers.set("Content-Type", "application/json");
  const response = await fetch(`${BASE}${path}`, { ...options, headers });
  if (
    response.status === 401 &&
    typeof window !== "undefined" &&
    !path.includes("/auth/login")
  ) {
    window.location.href = "/login";
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message =
      body?.detail?.error?.message ||
      body?.error?.message ||
      response.statusText;
    throw new Error(message);
  }
  return body as T;
}

export async function downloadJson(
  path: string,
  filename: string,
): Promise<void> {
  const body = await api<unknown>(path);
  const blob = new Blob([JSON.stringify(body, null, 2) + "\n"], {
    type: "application/json",
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

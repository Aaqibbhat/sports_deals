"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";

const BASE = process.env.NEXT_PUBLIC_API_BASE || "http://127.0.0.1:8000";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    let response: Response;
    try {
      response = await fetch(`${BASE}/api/v1/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: form.get("email"),
          password: form.get("password"),
        }),
      });
    } catch {
      setError(
        `Cannot reach the API at ${BASE}. Start it with: uv run sports-deals serve`,
      );
      return;
    }
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
      setError(body?.detail?.error?.message || "Sign-in failed");
      return;
    }
    localStorage.setItem("sports_token", body.token);
    localStorage.setItem("sports_user", JSON.stringify(body.user));
    router.push("/");
  }

  return (
    <main className="min-h-screen grid place-items-center bg-paper">
      <form
        onSubmit={onSubmit}
        className="bg-white border border-ink/10 rounded-lg p-8 w-[380px] flex flex-col gap-4"
      >
        <h1 className="text-2xl font-semibold">Sign in</h1>
        <p className="text-sm text-ink/70">
          Admin: <code className="text-xs">admin@localhost</code>. Viewer:{" "}
          <code className="text-xs">viewer@localhost</code>. Default password{" "}
          <code className="text-xs">changeme</code> unless you changed{" "}
          <code className="text-xs">SPORTS_DEALS_ADMIN_PASSWORD</code>.
        </p>
        <input
          name="email"
          defaultValue="admin@localhost"
          className="border rounded px-3 py-2"
        />
        <input
          name="password"
          type="password"
          defaultValue="changeme"
          className="border rounded px-3 py-2"
        />
        {error && <p className="text-brick text-sm">{error}</p>}
        <button className="bg-pine text-white rounded py-2">Continue</button>
      </form>
    </main>
  );
}

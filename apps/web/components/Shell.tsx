"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { currentUser, type User } from "@/lib/api";

const LINKS = [
  ["/", "Overview"],
  ["/reviews", "Reviews"],
  ["/brands", "Brands"],
  ["/deals", "Deals"],
  ["/entities", "Entities"],
  ["/sources", "Sources"],
  ["/analytics", "Analytics"],
  ["/pipeline", "Pipeline"],
  ["/settings", "Settings"],
];

const TABS = LINKS.map(([href]) => href).filter((href) => href !== "/");
const RETURN_KEY = "sports-tab-return";

function tabOf(path: string): string | null {
  return TABS.find((tab) => path === tab || path.startsWith(`${tab}/`)) ?? null;
}

function remembered(tab: string): string {
  try {
    const saved = JSON.parse(
      sessionStorage.getItem(RETURN_KEY) || "{}",
    ) as Record<string, string>;
    return saved[tab] || tab;
  } catch {
    return tab;
  }
}

function remember(tab: string, href: string) {
  try {
    const saved = JSON.parse(
      sessionStorage.getItem(RETURN_KEY) || "{}",
    ) as Record<string, string>;
    saved[tab] = href;
    sessionStorage.setItem(RETURN_KEY, JSON.stringify(saved));
  } catch {
    sessionStorage.setItem(RETURN_KEY, JSON.stringify({ [tab]: href }));
  }
}

function ShellFrame({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const search = useSearchParams();
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const query = search.toString();
  const here = query ? `${path}?${query}` : path;
  const tab = tabOf(path);
  const nested = Boolean(tab && path !== tab);

  useEffect(() => {
    const refresh = () => setUser(currentUser());
    refresh();
    window.addEventListener("sports-user", refresh);
    return () => window.removeEventListener("sports-user", refresh);
  }, [path]);

  useEffect(() => {
    if (!tab || path !== tab) return;
    remember(tab, here);
  }, [tab, path, here]);

  if (path === "/login") return <>{children}</>;

  return (
    <div className="min-h-screen grid grid-cols-[220px_1fr]">
      <aside className="bg-ink text-paper p-5 flex flex-col gap-6">
        <div>
          <p className="text-xs uppercase tracking-[0.2em] text-paper/60">
            Sponsorship
          </p>
          <p className="text-xl font-semibold">Intelligence</p>
        </div>
        <nav className="flex flex-col gap-1">
          {LINKS.map(([href, label]) => {
            const active =
              href === "/"
                ? path === "/"
                : path === href || path.startsWith(`${href}/`);
            return (
              <Link
                key={href}
                href={href}
                className={`rounded px-3 py-2 text-sm ${active ? "bg-pine text-white" : "text-paper/80 hover:bg-white/10"}`}
              >
                {label}
              </Link>
            );
          })}
        </nav>
        <div className="mt-auto text-sm text-paper/70">
          {user ? (
            <Link href="/profile" className="block text-paper hover:underline">
              {user.name}
            </Link>
          ) : (
            <p>Signed out</p>
          )}
          {user?.role &&
            user.role.toLowerCase() !== user.name.toLowerCase() && (
              <p className="capitalize">{user.role}</p>
            )}
          <button
            className="mt-3 underline"
            onClick={() => {
              localStorage.removeItem("sports_token");
              localStorage.removeItem("sports_user");
              router.push("/login");
            }}
          >
            Sign out
          </button>
        </div>
      </aside>
      <main className="p-8">
        {nested && (
          <button
            type="button"
            aria-label="Back"
            className="mb-4 inline-flex h-9 w-9 items-center justify-center rounded border bg-white text-lg"
            onClick={() => router.push(remembered(tab as string))}
          >
            ←
          </button>
        )}
        {children}
      </main>
    </div>
  );
}

export function Shell({ children }: { children: React.ReactNode }) {
  return (
    <Suspense fallback={<main className="p-8">Loading…</main>}>
      <ShellFrame>{children}</ShellFrame>
    </Suspense>
  );
}

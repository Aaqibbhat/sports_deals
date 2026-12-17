"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { FilterSelect } from "@/components/FilterSelect";

type Review = {
  review_id: string;
  queue: string;
  status: string;
  priority: string;
  reason: string;
};

function ReviewsPage() {
  const params = useSearchParams();
  const router = useRouter();
  const [items, setItems] = useState<Review[]>([]);
  const [error, setError] = useState("");
  const status = params.get("status") ?? "open";
  const queue = params.get("queue") || "";
  const statusValue = status === "all" ? "" : status;

  useEffect(() => {
    api<{ items: Review[] }>("/api/v1/reviews?limit=200")
      .then((body) => setItems(body.items))
      .catch((exc: Error) => setError(exc.message));
  }, []);

  function setFilter(key: string, value: string) {
    const query = new URLSearchParams(params.toString());
    if (key === "status" && value === "") query.set("status", "all");
    else if (key === "status" && value === "open") query.delete("status");
    else if (value) query.set(key, value);
    else query.delete(key);
    const suffix = query.toString();
    router.replace(suffix ? `/reviews?${suffix}` : "/reviews");
  }

  const queues = [
    ...new Set(items.map((item) => item.queue).filter(Boolean)),
  ].sort();
  const statuses = [
    ...new Set(items.map((item) => item.status).filter(Boolean)),
  ].sort();
  const shown = items.filter(
    (item) =>
      (status === "all" || item.status === status) &&
      (!queue || item.queue === queue),
  );

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-semibold">Review queue</h1>
      <div className="flex flex-wrap gap-3">
        <FilterSelect
          label="Status"
          value={statusValue}
          options={statuses.length ? statuses : ["open"]}
          onChange={(value) => setFilter("status", value)}
        />
        <FilterSelect
          label="Queue"
          value={queue}
          options={queues}
          onChange={(value) => setFilter("queue", value)}
        />
      </div>
      <p className="text-sm text-ink/70">
        {shown.length} cases. Approval still has to pass the gates.
      </p>
      {error && <p className="text-brick">{error}</p>}
      {shown.map((item) => (
        <Link
          key={item.review_id}
          href={`/reviews/${item.review_id}`}
          className="bg-white border rounded p-3"
        >
          <p className="text-xs uppercase text-ink/50">
            {item.queue} · {item.priority} · {item.status}
          </p>
          <p>{item.reason}</p>
        </Link>
      ))}
    </div>
  );
}

export default function ReviewsRoute() {
  return (
    <Suspense fallback={<p>Loading reviews…</p>}>
      <ReviewsPage />
    </Suspense>
  );
}

"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { FilterSelect } from "@/components/FilterSelect";
import { SourceLink } from "@/components/SourceLink";

type Source = {
  source_id: string;
  canonical_url: string;
  fetch_status: string;
  publisher: string;
};

function SourcesPage() {
  const params = useSearchParams();
  const router = useRouter();
  const [items, setItems] = useState<Source[]>([]);
  const [error, setError] = useState("");
  const fetchStatus = params.get("fetch_status") || "";

  useEffect(() => {
    api<{ items: Source[] }>("/api/v1/sources?limit=200")
      .then((body) => setItems(body.items))
      .catch((exc: Error) => setError(exc.message));
  }, []);

  function setStatus(value: string) {
    const query = new URLSearchParams(params.toString());
    if (value) query.set("fetch_status", value);
    else query.delete("fetch_status");
    const suffix = query.toString();
    router.replace(suffix ? `/sources?${suffix}` : "/sources");
  }

  const statuses = [
    ...new Set(items.map((source) => source.fetch_status).filter(Boolean)),
  ].sort();
  const shown = items.filter(
    (source) => !fetchStatus || source.fetch_status === fetchStatus,
  );

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-semibold">Sources</h1>
      <FilterSelect
        label="Fetch status"
        value={fetchStatus}
        options={statuses}
        onChange={setStatus}
      />
      {error && <p className="text-brick">{error}</p>}
      {shown.map((source) => (
        <div
          key={source.source_id}
          className="bg-white border rounded p-3 text-sm"
        >
          <p className="uppercase text-xs text-ink/50">
            {source.fetch_status} · {source.publisher}
          </p>
          <SourceLink
            className="underline break-all"
            href={source.canonical_url}
          >
            {source.canonical_url}
          </SourceLink>
        </div>
      ))}
    </div>
  );
}

export default function SourcesRoute() {
  return (
    <Suspense fallback={<p>Loading sources…</p>}>
      <SourcesPage />
    </Suspense>
  );
}

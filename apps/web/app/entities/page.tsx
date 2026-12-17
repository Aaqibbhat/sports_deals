"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { FilterSelect } from "@/components/FilterSelect";

type Entity = {
  entity_id: string;
  canonical_name: string;
  entity_type: string;
  sport: string;
  country: string;
};

function EntitiesPage() {
  const params = useSearchParams();
  const router = useRouter();
  const [items, setItems] = useState<Entity[]>([]);
  const [error, setError] = useState("");
  const entityType = params.get("entity_type") || "";
  const sport = params.get("sport") || "";

  useEffect(() => {
    api<{ items: Entity[] }>("/api/v1/entities?limit=200")
      .then((body) => setItems(body.items))
      .catch((exc: Error) => setError(exc.message));
  }, []);

  function setFilter(key: string, value: string) {
    const query = new URLSearchParams(params.toString());
    if (value) query.set(key, value);
    else query.delete(key);
    const suffix = query.toString();
    router.replace(suffix ? `/entities?${suffix}` : "/entities");
  }

  const types = [
    ...new Set(items.map((entity) => entity.entity_type).filter(Boolean)),
  ].sort();
  const sports = [
    ...new Set(items.map((entity) => entity.sport).filter(Boolean)),
  ].sort();
  const shown = items.filter(
    (entity) =>
      (!entityType || entity.entity_type === entityType) &&
      (!sport || entity.sport === sport),
  );

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-semibold">Entities</h1>
      <div className="flex flex-wrap gap-3">
        <FilterSelect
          label="Type"
          value={entityType}
          options={types}
          onChange={(value) => setFilter("entity_type", value)}
        />
        <FilterSelect
          label="Sport"
          value={sport}
          options={sports}
          onChange={(value) => setFilter("sport", value)}
        />
      </div>
      {error && <p className="text-brick">{error}</p>}
      <table className="w-full bg-white text-sm">
        <tbody>
          {shown.map((entity) => (
            <tr key={entity.entity_id} className="border-b">
              <td className="p-2">
                <Link
                  className="underline"
                  href={`/entities/${entity.entity_id}`}
                >
                  {entity.canonical_name}
                </Link>
              </td>
              <td>{entity.entity_type}</td>
              <td>{entity.sport}</td>
              <td>{entity.country}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function EntitiesRoute() {
  return (
    <Suspense fallback={<p>Loading entities…</p>}>
      <EntitiesPage />
    </Suspense>
  );
}

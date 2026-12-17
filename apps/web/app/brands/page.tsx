"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api, downloadJson } from "@/lib/api";

type Brand = {
  brand_id: string;
  legal_name: string;
  canonical_name: string;
  tier: string;
  website: string;
};
type Summary = {
  deal_count: number;
  verified_claim_count: number;
  held_claim_count: number;
};

export default function BrandsPage() {
  const [items, setItems] = useState<Brand[]>([]);
  const [summaries, setSummaries] = useState<Record<string, Summary>>({});
  const [error, setError] = useState("");

  function download(brand: Brand) {
    downloadJson(
      `/api/v1/brands/${brand.brand_id}/export`,
      `${brand.brand_id}.json`,
    ).catch((exc: Error) => setError(exc.message));
  }
  useEffect(() => {
    api<{ items: Brand[] }>("/api/v1/brands")
      .then((body) => {
        setItems(body.items);
        return Promise.all(
          body.items.map((brand) =>
            api<{ summary: Summary }>(`/api/v1/brands/${brand.brand_id}/export`)
              .then((doc) => [brand.brand_id, doc.summary] as const)
              .catch(() => null),
          ),
        );
      })
      .then((rows) => {
        if (!rows) return;
        setSummaries(Object.fromEntries(rows.filter((row) => row !== null)));
      })
      .catch((exc: Error) => setError(exc.message));
  }, []);
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-semibold">Brands</h1>
      {error && <p className="text-brick">{error}</p>}
      {items.map((brand) => (
        <div
          key={brand.brand_id}
          className="bg-white border rounded p-4 flex items-center justify-between gap-4"
        >
          <Link href={`/brands/${brand.brand_id}`}>
            <p className="font-semibold">{brand.legal_name}</p>
            <p className="text-sm text-ink/60">
              {brand.tier} · {brand.website}
            </p>
            {summaries[brand.brand_id] && (
              <p className="text-sm">
                {summaries[brand.brand_id].deal_count} deals ·{" "}
                {summaries[brand.brand_id].verified_claim_count} verified ·{" "}
                {summaries[brand.brand_id].held_claim_count} held
              </p>
            )}
          </Link>
          <button
            className="border rounded px-3 py-2 text-sm shrink-0"
            onClick={() => download(brand)}
          >
            Download JSON
          </button>
        </div>
      ))}
    </div>
  );
}

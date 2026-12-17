"use client";

import { useEffect, useState } from "react";
import { Bar, BarChart, ResponsiveContainer, XAxis, YAxis } from "recharts";
import { api } from "@/lib/api";

type Cost = {
  available: boolean;
  note?: string;
  generated_at?: string;
  totals?: Record<string, number>;
  by_brand?: Record<string, Record<string, number>>;
  by_step?: Record<string, Record<string, number>>;
};

const TOTALS: [string, string][] = [
  ["estimated_usd", "Estimated USD"],
  ["budget_usd", "Budget USD"],
  ["budget_unspent_usd", "Unspent USD"],
  ["tavily_searches", "Tavily searches"],
  ["tavily_searches_skipped", "Tavily searches skipped"],
  ["pages_fetched", "Pages fetched"],
  ["pages_skipped_hash", "Pages unchanged"],
  ["pages_sent_to_model", "Pages sent to the model"],
  ["input_tokens", "Input tokens"],
  ["output_tokens", "Output tokens"],
];

function CostReport({ cost }: { cost: Cost | null }) {
  if (!cost) return <p className="text-sm">Loading cost…</p>;
  if (!cost.available || !cost.totals)
    return <p className="text-sm">{cost.note}</p>;
  const brands = Object.entries(cost.by_brand || {});
  const steps = Object.entries(cost.by_step || {});
  return (
    <section className="flex flex-col gap-3">
      <h2 className="text-xl font-semibold">Cost</h2>
      <p className="text-sm text-ink/70">
        {cost.note} {cost.generated_at ? `Written ${cost.generated_at}.` : ""}
      </p>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        {TOTALS.map(([key, label]) => (
          <div key={key} className="bg-white border rounded p-3">
            <p className="text-xs text-ink/60">{label}</p>
            <p className="text-lg font-semibold">
              {cost.totals?.[key] ??
                (key === "tavily_searches"
                  ? cost.totals?.brave_searches
                  : key === "tavily_searches_skipped"
                    ? cost.totals?.brave_searches_skipped
                    : undefined) ??
                0}
            </p>
          </div>
        ))}
      </div>
      <div className="overflow-x-auto">
        <table className="bg-white text-sm w-full">
          <thead>
            <tr className="border-b text-left">
              <th className="p-2">Brand</th>
              <th className="p-2">USD</th>
              <th className="p-2">RSS</th>
              <th className="p-2">Tavily</th>
              <th className="p-2">Skipped</th>
              <th className="p-2">Fetched</th>
              <th className="p-2">Unreadable</th>
              <th className="p-2">Unchanged</th>
            </tr>
          </thead>
          <tbody>
            {brands.map(([name, row]) => (
              <tr key={name} className="border-b">
                <td className="p-2">{name}</td>
                <td className="p-2">{row.estimated_usd ?? 0}</td>
                <td className="p-2">{row.rss_reads ?? 0}</td>
                <td className="p-2">
                  {row.tavily_searches ?? row.brave_searches ?? 0}
                </td>
                <td className="p-2">
                  {row.tavily_searches_skipped ??
                    row.brave_searches_skipped ??
                    0}
                </td>
                <td className="p-2">{row.pages_fetched ?? 0}</td>
                <td className="p-2">{row.pages_unreadable ?? 0}</td>
                <td className="p-2">{row.pages_skipped_hash ?? 0}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="overflow-x-auto">
        <table className="bg-white text-sm w-full">
          <thead>
            <tr className="border-b text-left">
              <th className="p-2">Step</th>
              <th className="p-2">Detail</th>
              <th className="p-2">USD</th>
            </tr>
          </thead>
          <tbody>
            {steps.map(([name, row]) => (
              <tr key={name} className="border-b">
                <td className="p-2">{name}</td>
                <td className="p-2">
                  {Object.entries(row)
                    .filter(([key]) => key !== "estimated_usd")
                    .map(
                      ([key, value]) => `${key.replaceAll("_", " ")} ${value}`,
                    )
                    .join(" · ")}
                </td>
                <td className="p-2">{row.estimated_usd ?? 0}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export default function AnalyticsPage() {
  const [byBrand, setByBrand] = useState<{ brand: string; count: number }[]>(
    [],
  );
  const [byType, setByType] = useState<
    { entity_type: string; count: number }[]
  >([]);
  const [cost, setCost] = useState<Cost | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<{ items: { brand: string; count: number }[] }>(
      "/api/v1/analytics/deals-by-brand",
    )
      .then((body) => setByBrand(body.items))
      .catch((exc: Error) => setError(exc.message));
    api<{ items: { entity_type: string; count: number }[] }>(
      "/api/v1/analytics/deals-by-entity-type",
    )
      .then((body) => setByType(body.items))
      .catch(() => undefined);
    api<Cost>("/api/v1/analytics/cost")
      .then(setCost)
      .catch((exc: Error) => setError(exc.message));
  }, []);

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-3xl font-semibold">Analytics</h1>
      {error && <p className="text-brick">{error}</p>}
      <CostReport cost={cost} />
      <div className="bg-white border rounded p-4 h-64">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={byBrand}>
            <XAxis dataKey="brand" />
            <YAxis allowDecimals={false} />
            <Bar dataKey="count" fill="#0f6e56" />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <table className="bg-white text-sm w-full">
        <tbody>
          {byType.map((row) => (
            <tr key={row.entity_type} className="border-b">
              <td className="p-2">{row.entity_type || "unknown"}</td>
              <td>{row.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

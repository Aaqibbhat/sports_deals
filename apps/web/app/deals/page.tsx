"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { api } from "@/lib/api";
import { ConfidenceReason, ConfidenceScale } from "@/components/ConfidenceNote";
import { FilterSelect } from "@/components/FilterSelect";

type Deal = {
  deal_id: string;
  brand_legal_name: string;
  counterparty_name: string;
  entity_type: string;
  sport: string;
  deal_category: string;
  current_status: string;
  verification_status: string;
  confidence: string;
  confidence_reason: string;
};

const CATEGORIES = [
  "team sponsorship",
  "league sponsorship",
  "event sponsorship",
  "venue sponsorship",
  "naming rights",
  "kit or apparel",
  "official supplier",
];

function DealsPage() {
  const params = useSearchParams();
  const router = useRouter();
  const [items, setItems] = useState<Deal[]>([]);
  const [brands, setBrands] = useState<string[]>([]);
  const [error, setError] = useState("");
  const brand = params.get("brand") || "";
  const entityType = params.get("entity_type") || "";
  const category = params.get("deal_category") || "";
  const verification = params.get("verification") || "";
  const confidenceFilter = params.get("confidence") || "";

  useEffect(() => {
    api<{ items: Deal[] }>("/api/v1/deals?limit=200")
      .then((body) => setItems(body.items))
      .catch((exc: Error) => setError(exc.message));
    api<{ items: { legal_name: string }[] }>("/api/v1/brands")
      .then((body) => setBrands(body.items.map((item) => item.legal_name)))
      .catch(() => undefined);
  }, []);

  function setFilter(key: string, value: string) {
    const query = new URLSearchParams(params.toString());
    if (value) query.set(key, value);
    else query.delete(key);
    const suffix = query.toString();
    router.replace(suffix ? `/deals?${suffix}` : "/deals");
  }

  const shown = items.filter(
    (deal) =>
      (!brand || deal.brand_legal_name === brand) &&
      (!entityType || deal.entity_type === entityType) &&
      (!category || deal.deal_category === category) &&
      (!verification || deal.verification_status === verification) &&
      (!confidenceFilter || deal.confidence === confidenceFilter),
  );
  const entityTypes = [
    ...new Set(items.map((deal) => deal.entity_type).filter(Boolean)),
  ].sort();

  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-semibold">Deals</h1>
      <ConfidenceScale />
      <div className="flex flex-wrap gap-3">
        <FilterSelect
          label="Brand"
          value={brand}
          options={brands}
          onChange={(value) => setFilter("brand", value)}
        />
        <FilterSelect
          label="Type"
          value={entityType}
          options={
            entityTypes.length
              ? entityTypes
              : ["team", "league", "event", "venue"]
          }
          onChange={(value) => setFilter("entity_type", value)}
        />
        <FilterSelect
          label="Category"
          value={category}
          options={CATEGORIES}
          onChange={(value) => setFilter("deal_category", value)}
        />
        <FilterSelect
          label="Verification"
          value={verification}
          options={["verified", "held"]}
          onChange={(value) => setFilter("verification", value)}
        />
        <FilterSelect
          label="Confidence"
          value={confidenceFilter}
          options={["high", "medium", "low"]}
          onChange={(value) => setFilter("confidence", value)}
        />
      </div>
      {error && <p className="text-brick">{error}</p>}
      <table className="w-full bg-white text-sm">
        <thead>
          <tr className="text-left border-b">
            <th className="p-2">Brand</th>
            <th>Counterparty</th>
            <th>Type</th>
            <th>Category</th>
            <th>Status</th>
            <th>Verification</th>
            <th>Confidence</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((deal) => (
            <tr key={deal.deal_id} className="border-b">
              <td className="p-2">{deal.brand_legal_name}</td>
              <td>
                <Link className="underline" href={`/deals/${deal.deal_id}`}>
                  {deal.counterparty_name}
                </Link>
              </td>
              <td>{deal.entity_type}</td>
              <td>{deal.deal_category}</td>
              <td>{deal.current_status}</td>
              <td>{deal.verification_status}</td>
              <td className="align-top p-2">
                <p className="capitalize">{deal.confidence || "low"}</p>
                <ConfidenceReason reason={deal.confidence_reason} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function DealsRoute() {
  return (
    <Suspense fallback={<p>Loading deals…</p>}>
      <DealsPage />
    </Suspense>
  );
}

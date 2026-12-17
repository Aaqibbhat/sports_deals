"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";

type Cost = {
  available: boolean;
  totals?: { estimated_usd: number; budget_unspent_usd: number };
};

type Summary = {
  brands: number;
  deals: number;
  verified_claims: number;
  held_claims: number;
  open_reviews: number;
  sources: number;
};

export default function OverviewPage() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [cost, setCost] = useState<Cost | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Summary>("/api/v1/dashboard/summary")
      .then(setSummary)
      .catch((exc: Error) => setError(exc.message));
    api<Cost>("/api/v1/analytics/cost")
      .then(setCost)
      .catch(() => undefined);
  }, []);

  if (error) return <p className="text-brick">{error}</p>;
  if (!summary) return <p>Loading the ledger…</p>;
  const cards = [
    ["Brands", summary.brands],
    ["Deals", summary.deals],
    ["Verified claims", summary.verified_claims],
    ["Held claims", summary.held_claims],
    ["Open reviews", summary.open_reviews],
    ["Sources", summary.sources],
  ];
  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-3xl font-semibold">Overview</h1>
      <div className="grid grid-cols-3 gap-4">
        {cards.map(([label, value]) => (
          <div
            key={String(label)}
            className="bg-white border border-ink/10 rounded-lg p-4"
          >
            <p className="text-sm text-ink/60">{label}</p>
            <p className="text-3xl font-semibold">{value}</p>
          </div>
        ))}
      </div>
      {cost?.available && cost.totals && (
        <p className="text-sm">
          Estimated cost USD {cost.totals.estimated_usd}. Budget still unspent
          USD {cost.totals.budget_unspent_usd}.{" "}
          <Link className="underline" href="/analytics">
            Cost by brand and step
          </Link>
          .
        </p>
      )}
      <p className="text-sm">
        Held rows stay in the dataset. Only verified rows passed the quote,
        identity, and source gates.{" "}
        <Link className="underline" href="/reviews">
          Open the review queue
        </Link>
        .
      </p>
    </div>
  );
}

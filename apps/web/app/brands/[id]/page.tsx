"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api, currentUser, downloadJson } from "@/lib/api";
import { ConfidenceReason } from "@/components/ConfidenceNote";
import { SourceLink } from "@/components/SourceLink";

type Claim = {
  claim_id: string;
  quoted_line: string;
  source_url: string;
  status: string;
  start_date: string;
  end_date: string;
  fee: string;
  confidence: string;
  confidence_reason: string;
  claim_action: string;
  resolution: string;
  resolution_reason: string;
  held_reason: string;
};

type Dated = { value: string; precision: string } | null;

type Deal = {
  deal_id: string;
  counterparty: {
    canonical_name: string;
    entity_type: string;
    sport: string | null;
  };
  deal_category: string;
  current_status: string;
  verification_status: string;
  confidence: string;
  confidence_reason: string;
  current_term: {
    effective_from: Dated;
    effective_until: Dated;
    term_status: string;
  } | null;
  claims: Claim[];
};

type ExportDoc = {
  generated_at: string;
  summary: {
    deal_count: number;
    active_deal_count: number;
    counterparty_count: number;
    verified_claim_count: number;
    held_claim_count: number;
  };
  deals: Deal[];
  brand: { legal_name: string };
};

function when(value: Dated): string {
  return value?.value || "not stated";
}

export default function BrandDetailPage() {
  const params = useParams<{ id: string }>();
  const [doc, setDoc] = useState<ExportDoc | null>(null);
  const [error, setError] = useState("");
  const [admin, setAdmin] = useState(false);

  useEffect(() => {
    setAdmin(currentUser()?.role === "admin");
    api<ExportDoc>(`/api/v1/brands/${params.id}/export`)
      .then(setDoc)
      .catch((exc: Error) => setError(exc.message));
  }, [params.id]);

  if (error) return <p className="text-brick">{error}</p>;
  if (!doc) return <p>Loading…</p>;

  const summary = [
    ["Deals", doc.summary.deal_count],
    ["Active", doc.summary.active_deal_count],
    ["Counterparties", doc.summary.counterparty_count],
    ["Verified claims", doc.summary.verified_claim_count],
    ["Held claims", doc.summary.held_claim_count],
  ];

  return (
    <div className="flex flex-col gap-6 max-w-4xl">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 className="text-3xl font-semibold">{doc.brand.legal_name}</h1>
          <p className="text-sm text-ink/60">
            Export written {doc.generated_at}
          </p>
        </div>
        <div className="flex gap-2">
          {admin && (
            <Link
              className="border rounded px-3 py-2 text-sm"
              href={`/settings?edit=${params.id}`}
            >
              Edit brand
            </Link>
          )}
          <button
            className="border rounded px-3 py-2 text-sm"
            onClick={() =>
              downloadJson(
                `/api/v1/brands/${params.id}/export`,
                `${params.id}.json`,
              ).catch((exc: Error) => setError(exc.message))
            }
          >
            Download JSON
          </button>
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        {summary.map(([label, value]) => (
          <div key={String(label)} className="bg-white border rounded p-3">
            <p className="text-xs text-ink/60">{label}</p>
            <p className="text-2xl font-semibold">{value}</p>
          </div>
        ))}
      </div>
      {doc.deals.map((deal) => (
        <article
          key={deal.deal_id}
          className="bg-white border rounded p-4 flex flex-col gap-3"
        >
          <div>
            <h2 className="text-xl font-semibold">
              {deal.counterparty.canonical_name}
            </h2>
            <p className="text-sm text-ink/70">
              {deal.deal_category}
              {deal.counterparty.sport
                ? ` · ${deal.counterparty.sport}`
                : ""} · {deal.counterparty.entity_type} ·{" "}
              {deal.verification_status} · {deal.current_status} · confidence{" "}
              <span className="capitalize">{deal.confidence || "low"}</span>
            </p>
            <ConfidenceReason reason={deal.confidence_reason} />
            <p className="text-sm">
              From {when(deal.current_term?.effective_from ?? null)} until{" "}
              {when(deal.current_term?.effective_until ?? null)}
            </p>
          </div>
          {deal.claims.map((claim) => (
            <blockquote
              key={claim.claim_id}
              className="border-l-4 border-pine pl-3"
            >
              <p className="text-xs uppercase tracking-wide text-ink/50">
                {claim.status} · {claim.resolution || "unresolved"} ·{" "}
                {claim.confidence}
                {claim.claim_action ? ` · ${claim.claim_action}` : ""}
                {claim.end_date ? ` · through ${claim.end_date}` : ""}
                {claim.fee ? ` · ${claim.fee}` : ""}
                {claim.held_reason ? ` · ${claim.held_reason}` : ""}
              </p>
              <ConfidenceReason reason={claim.confidence_reason} />
              <p className="mt-1">
                {claim.quoted_line || "No quote. The page could not be read."}
              </p>
              {claim.resolution_reason && (
                <p className="mt-1 text-sm text-ink/70">
                  {claim.resolution_reason}
                </p>
              )}
              {claim.source_url && (
                <SourceLink
                  className="text-sm underline break-all"
                  href={claim.source_url}
                >
                  {claim.source_url}
                </SourceLink>
              )}
            </blockquote>
          ))}
        </article>
      ))}
    </div>
  );
}

"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { ConfidenceReason, ConfidenceScale } from "@/components/ConfidenceNote";
import { SourceLink } from "@/components/SourceLink";

type Claim = {
  claim_id: string;
  quoted_line: string;
  source_url: string;
  status: string;
  end_date: string;
  resolution: string;
  resolution_reason: string;
  held_reason: string;
  confidence: string;
  confidence_reason: string;
};

export default function DealDetailPage() {
  const params = useParams<{ id: string }>();
  const [deal, setDeal] = useState<{
    counterparty_name: string;
    brand_legal_name: string;
    deal_category: string;
    verification_status: string;
    confidence: string;
    confidence_reason: string;
    claims: Claim[];
  } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<typeof deal>(`/api/v1/deals/${params.id}`)
      .then(setDeal)
      .catch((exc: Error) => setError(exc.message));
  }, [params.id]);

  if (error) return <p className="text-brick">{error}</p>;
  if (!deal) return <p>Loading…</p>;
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-semibold">
        {deal.brand_legal_name} · {deal.counterparty_name}
      </h1>
      <ConfidenceScale />
      <div className="text-ink/70">
        <p>
          {deal.deal_category} · {deal.verification_status} · confidence{" "}
          <span className="capitalize">{deal.confidence || "low"}</span>
        </p>
        <ConfidenceReason reason={deal.confidence_reason} />
      </div>
      {deal.claims.map((claim) => (
        <article
          key={claim.claim_id}
          className="bg-white border border-ink/10 rounded p-4"
        >
          <p className="text-xs uppercase tracking-wide text-ink/50">
            {claim.status} · {claim.resolution || "unresolved"} ·{" "}
            {claim.confidence}
            {claim.end_date ? ` · through ${claim.end_date}` : ""}
            {claim.held_reason ? ` · ${claim.held_reason}` : ""}
          </p>
          <ConfidenceReason reason={claim.confidence_reason} />
          <p className="mt-2">
            {claim.quoted_line || "No quote. The page could not be read."}
          </p>
          <p className="mt-2 text-sm">{claim.resolution_reason}</p>
          {claim.source_url && (
            <SourceLink
              className="text-sm underline break-all"
              href={claim.source_url}
            >
              {claim.source_url}
            </SourceLink>
          )}
        </article>
      ))}
    </div>
  );
}

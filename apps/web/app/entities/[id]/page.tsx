"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";

export default function EntityDetailPage() {
  const params = useParams<{ id: string }>();
  const [entity, setEntity] = useState<{
    canonical_name: string;
    entity_type: string;
    sport: string;
    deals: {
      deal_id: string;
      brand_legal_name: string;
      deal_category: string;
    }[];
  } | null>(null);
  const [message, setMessage] = useState("");

  useEffect(() => {
    api<typeof entity>(`/api/v1/entities/${params.id}`)
      .then(setEntity)
      .catch((exc: Error) => setMessage(exc.message));
  }, [params.id]);

  if (!entity) return <p>{message || "Loading…"}</p>;
  return (
    <div className="flex flex-col gap-4">
      <h1 className="text-3xl font-semibold">{entity.canonical_name}</h1>
      <p>
        {entity.entity_type} · {entity.sport}
      </p>
      <button
        className="border rounded px-3 py-2 w-fit"
        onClick={() =>
          api(`/api/v1/entities/${params.id}/add-alias`, {
            method: "POST",
            body: JSON.stringify({
              alias: "proposed alias",
              reason:
                "Recorded for review. The registry file does not change by itself.",
            }),
          })
            .then(() => setMessage("Alias proposal is in the review queue."))
            .catch((exc: Error) => setMessage(exc.message))
        }
      >
        Propose an alias
      </button>
      {message && <p>{message}</p>}
      {entity.deals.map((deal) => (
        <Link
          key={deal.deal_id}
          className="underline"
          href={`/deals/${deal.deal_id}`}
        >
          {deal.brand_legal_name} · {deal.deal_category}
        </Link>
      ))}
    </div>
  );
}

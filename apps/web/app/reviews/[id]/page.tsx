"use client";

import { useEffect, useState } from "react";
import { useParams } from "next/navigation";
import { api } from "@/lib/api";
import { SourceLink } from "@/components/SourceLink";

type Review = {
  review_id: string;
  status: string;
  version: number;
  reason: string;
  claim: {
    quoted_line: string;
    source_url: string;
    brand: string;
    other_party: string;
    status: string;
    held_reason: string;
  } | null;
};

export default function ReviewDetailPage() {
  const params = useParams<{ id: string }>();
  const [review, setReview] = useState<Review | null>(null);
  const [message, setMessage] = useState("");

  function load() {
    api<Review>(`/api/v1/reviews/${params.id}`)
      .then(setReview)
      .catch((exc: Error) => setMessage(exc.message));
  }
  useEffect(load, [params.id]);

  async function act(action: string) {
    try {
      await api(`/api/v1/reviews/${params.id}/${action}`, {
        method: "POST",
        body: JSON.stringify({
          reason: "Checked against the quote.",
          version: review?.version,
        }),
      });
      setMessage(`${action} recorded.`);
      load();
    } catch (exc) {
      setMessage(exc instanceof Error ? exc.message : "Request failed");
    }
  }

  if (!review) return <p>{message || "Loading…"}</p>;
  return (
    <div className="flex flex-col gap-4 max-w-3xl">
      <h1 className="text-3xl font-semibold">Review</h1>
      <p className="text-sm uppercase text-ink/50">
        {review.status} · version {review.version}
      </p>
      <p>{review.reason}</p>
      {review.claim && (
        <blockquote className="bg-white border-l-4 border-pine p-4">
          <p>{review.claim.quoted_line || "No quote on this row."}</p>
          <p className="text-sm mt-2">
            {review.claim.brand} ·{" "}
            {review.claim.other_party || "party not established"} ·{" "}
            {review.claim.held_reason}
          </p>
          {review.claim.source_url && (
            <SourceLink
              className="underline text-sm break-all"
              href={review.claim.source_url}
            >
              {review.claim.source_url}
            </SourceLink>
          )}
        </blockquote>
      )}
      <div className="flex gap-2">
        <button
          className="bg-pine text-white rounded px-3 py-2"
          onClick={() => act("approve")}
        >
          Approve
        </button>
        <button
          className="border rounded px-3 py-2"
          onClick={() => act("reject")}
        >
          Reject
        </button>
        <button
          className="border rounded px-3 py-2"
          onClick={() => act("defer")}
        >
          Defer
        </button>
        <button
          className="border rounded px-3 py-2"
          onClick={() => act("escalate")}
        >
          Escalate
        </button>
      </div>
      {message && <p>{message}</p>}
    </div>
  );
}

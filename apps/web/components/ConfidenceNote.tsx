export function ConfidenceScale() {
  return (
    <p className="text-sm text-ink/70 bg-white border rounded p-3">
      <span className="font-medium text-ink">Confidence heuristic</span>{" "}
      (README): <span className="font-medium">High</span> when the source is an
      official brand or counterparty page, or when verified claims in the same
      deal appear on two or more independent registrable domains.{" "}
      <span className="font-medium">Medium</span> for a single verified news or
      non-official host. <span className="font-medium">Low</span> for held or
      unverified claims. A second host raises confidence; duplicate syndication
      on one domain still counts as one source.
    </p>
  );
}

export function ConfidenceReason({ reason }: { reason?: string }) {
  if (!reason) return null;
  return <p className="text-xs text-ink/60 mt-1 max-w-xl">{reason}</p>;
}

"use client";

export const TIERS = ["tier_1", "tier_2", "tier_3"];

export const EMPTY_BRAND = {
  legal_name: "",
  canonical_name: "",
  website: "",
  brand_id: "",
  tier: "tier_1",
  domains: "",
  strong_aliases: "",
  weak_aliases: "",
  negative_names: "",
  negative_domains: "",
  subsidiary_names: "",
  extra_terms: "",
  seed_urls: "",
  rss_queries: "",
  tavily_queries: "",
  checklist: "",
};

export type BrandDraft = typeof EMPTY_BRAND;

export type BrandRecord = {
  brand_id: string;
  legal_name: string;
  canonical_name: string;
  website: string;
  tier: string;
  domains: string[];
  strong_aliases: string[];
  weak_aliases: string[];
  negative_names: string[];
  negative_domains: string[];
  subsidiary_names: string[];
  extra_terms: string[];
  seed_urls: string[];
  rss_queries: string[];
  tavily_queries: string[];
  checklist: { party: string; deal_type: string; note: string }[];
};

export function splitList(value: string): string[] {
  return value
    .split(/[\n,]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

export function splitLines(value: string): string[] {
  return value
    .split("\n")
    .map((item) => item.trim())
    .filter(Boolean);
}

export function draftFromRecord(record: BrandRecord): BrandDraft {
  return {
    legal_name: record.legal_name,
    canonical_name: record.canonical_name,
    website: record.website,
    brand_id: record.brand_id,
    tier: record.tier,
    domains: record.domains.join(", "),
    strong_aliases: record.strong_aliases.join("\n"),
    weak_aliases: record.weak_aliases.join("\n"),
    negative_names: record.negative_names.join("\n"),
    negative_domains: record.negative_domains.join(", "),
    subsidiary_names: record.subsidiary_names.join("\n"),
    extra_terms: record.extra_terms.join("\n"),
    seed_urls: record.seed_urls.join("\n"),
    rss_queries: record.rss_queries.join("\n"),
    tavily_queries: record.tavily_queries.join("\n"),
    checklist: record.checklist
      .map((row) =>
        [row.party, row.deal_type, row.note].filter(Boolean).join(" | "),
      )
      .join("\n"),
  };
}

export function payloadFromDraft(draft: BrandDraft) {
  return {
    legal_name: draft.legal_name,
    canonical_name: draft.canonical_name,
    website: draft.website,
    brand_id: draft.brand_id,
    tier: draft.tier,
    domains: splitList(draft.domains),
    strong_aliases: splitList(draft.strong_aliases),
    weak_aliases: splitList(draft.weak_aliases),
    negative_names: splitList(draft.negative_names),
    negative_domains: splitList(draft.negative_domains),
    subsidiary_names: splitList(draft.subsidiary_names),
    extra_terms: splitList(draft.extra_terms),
    seed_urls: splitLines(draft.seed_urls),
    rss_queries: splitLines(draft.rss_queries),
    tavily_queries: splitLines(draft.tavily_queries),
    checklist: splitLines(draft.checklist),
  };
}

export function BrandFields({
  draft,
  setField,
  lockBrandId = false,
}: {
  draft: BrandDraft;
  setField: (field: keyof BrandDraft, value: string) => void;
  lockBrandId?: boolean;
}) {
  return (
    <>
      <label className="text-sm flex flex-col gap-1">
        Legal name
        <input
          className="border rounded px-3 py-2"
          value={draft.legal_name}
          onChange={(event) => setField("legal_name", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Canonical name
        <input
          className="border rounded px-3 py-2"
          value={draft.canonical_name}
          onChange={(event) => setField("canonical_name", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Website
        <input
          className="border rounded px-3 py-2"
          placeholder="https://www.example.com"
          value={draft.website}
          onChange={(event) => setField("website", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Brand id
        <input
          className="border rounded px-3 py-2 font-mono"
          placeholder="brand_example (optional)"
          value={draft.brand_id}
          disabled={lockBrandId}
          onChange={(event) => setField("brand_id", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Tier
        <select
          className="border rounded px-3 py-2 bg-white"
          value={draft.tier}
          onChange={(event) => setField("tier", event.target.value)}
        >
          {TIERS.map((tier) => (
            <option key={tier} value={tier}>
              {tier}
            </option>
          ))}
        </select>
      </label>
      <label className="text-sm flex flex-col gap-1">
        Domains
        <input
          className="border rounded px-3 py-2"
          placeholder="example.com, shop.example.com"
          value={draft.domains}
          onChange={(event) => setField("domains", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Strong aliases
        <textarea
          className="border rounded px-3 py-2"
          rows={2}
          placeholder="One per line, or comma-separated"
          value={draft.strong_aliases}
          onChange={(event) => setField("strong_aliases", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Weak aliases
        <textarea
          className="border rounded px-3 py-2"
          rows={2}
          value={draft.weak_aliases}
          onChange={(event) => setField("weak_aliases", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Negative names
        <textarea
          className="border rounded px-3 py-2"
          rows={2}
          placeholder="Namesakes that must be held as wrong_entity"
          value={draft.negative_names}
          onChange={(event) => setField("negative_names", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Negative domains
        <input
          className="border rounded px-3 py-2"
          value={draft.negative_domains}
          onChange={(event) => setField("negative_domains", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Subsidiary names
        <textarea
          className="border rounded px-3 py-2"
          rows={2}
          placeholder="Count only when the quote also names the brand"
          value={draft.subsidiary_names}
          onChange={(event) => setField("subsidiary_names", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Extra search terms
        <textarea
          className="border rounded px-3 py-2"
          rows={2}
          placeholder="Known counterparties or league names"
          value={draft.extra_terms}
          onChange={(event) => setField("extra_terms", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Seed URLs
        <textarea
          className="border rounded px-3 py-2"
          rows={3}
          placeholder="One URL per line. The website is always seeded."
          value={draft.seed_urls}
          onChange={(event) => setField("seed_urls", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        RSS queries
        <textarea
          className="border rounded px-3 py-2"
          rows={2}
          placeholder="Optional. Defaults are generated from the brand name."
          value={draft.rss_queries}
          onChange={(event) => setField("rss_queries", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Tavily queries
        <textarea
          className="border rounded px-3 py-2"
          rows={2}
          placeholder="Optional. Defaults are generated from the brand name."
          value={draft.tavily_queries}
          onChange={(event) => setField("tavily_queries", event.target.value)}
        />
      </label>
      <label className="text-sm flex flex-col gap-1">
        Checklist
        <textarea
          className="border rounded px-3 py-2"
          rows={3}
          placeholder="One expected deal per line: party | deal type | note"
          value={draft.checklist}
          onChange={(event) => setField("checklist", event.target.value)}
        />
      </label>
    </>
  );
}

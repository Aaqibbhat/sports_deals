import json
import sys
from pathlib import Path
from typing import Literal

from openai import OpenAI
from pydantic import BaseModel, Field
from tavily import TavilyClient

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))

from sports_deals.settings import openai_key, tavily_key  # noqa: E402 — loads ROOT/.env


def _require_keys() -> tuple[TavilyClient, OpenAI]:
    t_key = tavily_key()
    o_key = openai_key()
    missing = [
        name for name, val in (("TAVILY_API_KEY", t_key), ("OPENAI_API_KEY", o_key)) if not val
    ]
    if missing:
        raise SystemExit(
            "Missing " + ", ".join(missing) + f". Set them in {_ROOT / '.env'} or the environment."
        )
    return TavilyClient(api_key=t_key), OpenAI(api_key=o_key)


# 1. Define your Pydantic schema (same as before)
class SponsorshipDeal(BaseModel):
    brand: Literal["Nike", "Adidas", "Puma"]
    other_party: str
    deal_type: str
    start_date: str | None = None
    end_date: str | None = None
    fee: str | None = None
    source_url: str
    quoted_line: str
    confidence: int = Field(ge=1, le=5)
    status: str


class SponsorshipDataset(BaseModel):
    readme_confidence_scale: str
    deals: list[SponsorshipDeal]


# 2. Define the Tavily tool schema for OpenAI
tools = [
    {
        "type": "function",
        "function": {
            "name": "tavily_search",
            "description": "Search the web for official sports sponsorship announcements, contract end dates, and reported financial fees.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Targeted search query (e.g., 'Nike FC Barcelona contract extension fee end date').",
                    }
                },
                "required": ["query"],
            },
        },
    }
]


def execute_tavily_search(query: str, client: TavilyClient) -> str:
    response = client.search(
        query=query,
        search_depth="advanced",
        max_results=4,
        include_raw_content=True,
        exclude_domains=["twitter.com", "x.com", "reddit.com"],
    )
    results = []
    for r in response.get("results", []):
        text = (r.get("raw_content") or r.get("content") or "")[:4000]
        results.append(f"URL: {r.get('url')}\nCONTENT: {text}")
    return "\n---\n".join(results)


# 3. Run the Agentic Loop + Final Structured Output
def run_agentic_extraction(
    brand: str,
    tavily_client: TavilyClient,
    openai_client: OpenAI,
    max_steps: int = 6,
) -> SponsorshipDataset:
    messages = [
        {
            "role": "system",
            "content": (
                "You are a sports sponsorship researcher. Use the tavily_search tool to find major "
                "institutional sponsorships (teams, leagues, events, venues, naming rights, kit/apparel, official suppliers) "
                "for the target brand. Exclude individual athletes. "
                "If an official release omits the fee or contract end year, run a follow-up search to check if tier-1 "
                "sports business media reported the figures. Stop searching once you have strong coverage."
            ),
        },
        {"role": "user", "content": f"Build a verified sponsorship dataset for {brand}."},
    ]

    for _ in range(max_steps):
        response = openai_client.chat.completions.create(
            model="gpt-4o", messages=messages, tools=tools, tool_choice="auto"
        )
        msg = response.choices[0].message
        messages.append(msg)

        # If the LLM is done searching, break out to format the final output
        if not msg.tool_calls:
            break

        # Execute every search query the LLM requested in parallel
        for tool_call in msg.tool_calls:
            args = json.loads(tool_call.function.arguments)
            print(f"Agent searching: {args['query']}")
            search_output = execute_tavily_search(args["query"], tavily_client)
            messages.append(
                {"role": "tool", "tool_call_id": tool_call.id, "content": search_output}
            )

    # Final pass: enforce your strict Pydantic schema on the gathered research
    final_completion = openai_client.beta.chat.completions.parse(
        model="gpt-4o-2024-08-06",
        messages=messages
        + [
            {
                "role": "user",
                "content": "Now format all verified findings strictly into the SponsorshipDataset schema.",
            }
        ],
        response_format=SponsorshipDataset,
        temperature=0.0,
    )
    return final_completion.choices[0].message.parsed


if __name__ == "__main__":
    tavily_client, openai_client = _require_keys()
    dataset = run_agentic_extraction("Nike", tavily_client, openai_client)
    print(dataset.model_dump_json(indent=2))

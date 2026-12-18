# Design note

The hand-in is a ledger, not a model. `uv run sports-deals` fetches pages, proposes claims from sentences, and keeps a row only as verified when the code can find the quote, the company, the party, and any date or fee inside that same sentence. The files in `data/` are generated from that ledger. The API is a view of the same ledger, with roles, so a reviewer cannot bless a quote the gate would reject.

## What actually choked

Identity was the sharp edge. Sierra Nevada Brewing Company has a real Kings deal, and those rows are in the file as `wrong_entity`. The corporation's own page is what verified the Colorado Rockies. A shared word in the name was never enough.

The quote gate is the other choke. The model, when a key is present, is only allowed to point at a sentence we already cut from the page. Dates and fees are read by code from that sentence. This run filled no fees, because the sentences did not state an amount and a currency together. That is a blank, not a guess. Nike's 10-K was fetched once (CIK 0000320187) and it does not name the kit deals, so the demand-creation figure is not a denominator.

The correction is the Nike–NFL relationship. The NFL.com headline says the partnership runs through 2038. The 2018 Investopedia headline says through 2028. Both rows are in `clu_91474f1444d6362d`. The official host wins. The 2028 row is superseded and still in the file. A sentence that names the renewal but states no date does not get to erase a sentence that states the year.

Wikipedia was a seed. Athlete lines came out `out_of_scope`. The rest of that page is `weak_source`, because an encyclopedia is not an official page and not a news article. Some news hosts returned a challenge page or a 403. Those are `unreadable`. They were not retried and not bypassed. Without `TAVILY_API_KEY`, historical Tavily queries are skipped and the budget is unspent. Manual queries in `config/discovery.json` and generated ones from `config/keywords.toml` share the same sponsorship taxonomy as on-page extraction, so discovery and sentence cues do not drift. That gap is in `data/coverage.json`. It is not filled in.

The gold file is 30 claims I marked from the quotes. Precision on the labelled verified rows is 0.923. The miss is a Raley's sentence about a food committee at Golden 1 Center that the type rules called a venue sponsorship. The judge did not run, because there is no `OPENAI_API_KEY`. I am not going to invent an agreement rate.

## How the same stages survive 50,000 brands

Do not search every brand every day. The registry already carries a tier. Tier 1 gets the daily RSS lookback and a small Tavily budget per brand (`config/prices.toml`). Tier 2 and 3 get a weekly or monthly pass, plus a refresh when a known URL changes. A content hash and `If-None-Match` skip the extractor. A failed brand does not move its watermark, so the next pass retries that brand instead of skipping a hole. Crawl4AI, if it is installed, renders at most five empty shells in a run. It is not the default fetcher.

Claims stay append-only, clustered by brand, party, and deal type. A renewal is a new row and a new term. The export is rebuilt from the ledger, validated, and swapped into place. Review is a queue over the held and contested rows, and the API writes an audit line. At 50,000 brands the expensive part is discovery, not the database. The way through is a budget per brand, a hash in front of the model, and a human only where the quote or the identity is not settled.

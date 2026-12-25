---
name: search-papers
description: Find the literature an AIRAS research rests on with the AIRAS search tools, and list the papers it uses in `verification/execution.json` so that the experiment run fetches them and the verification checks them. Use at the start of a research, and whenever the hypothesis or the declarations need more literature.
---

# Search papers

The verification accepts a paper only when it came from the AIRAS search
tools or the user gave it in this conversation (an arXiv URL or
`arXiv:<id>`), and it checks this against the agent log. Other web
searches are allowed and recorded, but a paper first seen there cannot
be used.

1. **Write queries** yourself: 2–4 queries of 1–4 keywords each
   (academic search backends match keywords, not sentences), covering
   the method, the task and other phrasings.
2. **Search** with `search_papers`. Check `search_errors` per source
   instead of assuming every backend answered. Search again with other
   keywords when the results are thin.
3. **List the papers the research uses** in `verification/execution.json`
   under `literature`, each with its identifier and version (`source`,
   e.g. `arXiv:1706.03762v7`) and where its e-print is fetched from
   (`url`). The run fetches them and records their checksums; the
   declarations (`declare-research`) say what the research takes from
   each. A repository is listed the same way
   (`github:<owner>/<repository>@<commit>`, with the `url` of its tar
   at that commit), and only when the user gave its URL with the commit.

**Output**: the search results in the agent log, and the papers the
research uses listed under `literature`.

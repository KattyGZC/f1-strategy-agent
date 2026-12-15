# 0024. The Sporting Regulations are kept per edition, split by article and embedded in pgvector

- Status: Accepted
- Date: 2026-11-23

## Context

The assistant answers rule questions applied to a race ("Why was there a safety car on lap 30?") by crossing race control with the FIA Formula 1 Sporting Regulations (`docs/specs/phase-6-assistant.md`). The spec left open which seasons are indexed, whether race control is embedded, and where the PDFs come from (open questions 1 to 3). Facts checked on 2026-11-23:

- **Editions.** The FIA publishes the regulations as PDFs on https://www.fia.com/regulation/category/110, several dated issues per season: 2024 from Issue 1 (2023-09-26) to Issue 7 (2024-07-31); 2025 from Issue 1 (2024-07-31) to Issue 5 (2025-04-30); 2026 as "FIA 2026 F1 Regulations - Section B [Sporting]", from Iss 01 (2024-10-17) to Iss 09 (2026-10-01).
- **File names do not follow one pattern:** `/sites/default/files/` or `/system/files/documents/`, `issue_7` or `iss_09` or `iss03`, some with suffixes.
- **Format.** The PDFs are text-based. Up to 2025, articles read `55) SAFETY CAR`, then `55.1 ...`, with points cited as `30.5n)`. In 2026 they read `B5.10 Formation Lap(s) Behind Safety Car`, then `B5.10.1`, with points `a.`, and the numbers sit in a margin column.
- **Copyright.** The FIA's website terms (https://www.fia.com/file/83930/download):
  - 3.4: the copyright of the sporting regulations "vests exclusively in the FIA".
  - 3.5: reproducing or distributing them without written consent "is strictly forbidden".
  - 3.6: "short extracts of FIA Publications may be quoted provided always that the corresponding FIA Publication is duly referenced".
  - 3.8: "Deep-linking to some pages of the Website is tolerated".
  - The terms do not say whether indexing the text privately for search is allowed. That is a legal question this ADR cannot settle.
- **Voyage AI.**
  - Embedding models (https://docs.voyageai.com/docs/embeddings): `voyage-4` is the current general-purpose and multilingual model, 32K tokens of context, 1024 dimensions by default (256, 512 or 2048 on request), and `input_type` `document` or `query`.
  - Price (https://docs.voyageai.com/docs/pricing): 0.06 USD per million tokens, after 200M free.
  - The FAQ (https://docs.voyageai.com/docs/faq) says "Voyage AI embeddings are normalized to length 1", and "Cosine similarity is equivalent to dot-product similarity".
  - The official SDK `voyageai` 0.6.0 depends on `requests`, `aiohttp`, `tenacity`, `numpy`, `aiolimiter`, `pillow`, `pydantic`, `tokenizers` and `langchain-text-splitters` (https://pypi.org/pypi/voyageai/json).
- **`pypdf`** 7.1.1 is BSD-3-Clause with no runtime dependency on Python 3.12 (https://pypi.org/pypi/pypdf/json). `pymupdf` is AGPL. The author approved `pypdf` on 2026-11-23.

## Options

1. **Commit the PDFs to the repository.** Reproducible offline, but the repository is public, so committing them would be the redistribution the terms forbid.
2. **Embed race control as well as the regulations.** But race control messages are rows with ids, which a query reaches exactly and cites by key; embedding them adds cost and a second, fuzzier path to the same fact.
3. **Download each edition from a manifest of URLs and hashes, store it as received, split it by article and embed only the regulations.**

## Decision

Option 3. Every edition in force at a race of the clean model is listed in a committed manifest, downloaded by `make ingest-rules`, kept as received in MongoDB, split by article, embedded with `voyage-4` at 1024 dimensions, and searched in the edition in force at the date of the race asked about. Race control is reached through the `race_control` tool, never embedded.

## Consequences

**The manifest.**
- `backend/src/f1_strategy/adapters/rules_manifest.json` (committed) lists per edition: the season, the document (`sporting`, or `sporting_section_b` from 2026), the issue, its revision (1 unless the FIA published more than one), its publication date, the PDF's URL on fia.com and its SHA-256.
- The URLs are written by hand from the FIA's listing, since the file names follow no pattern.
- Adding an edition is a manifest change.
- **The date is the issue's own** (added 2026-11-30, phase 6 plan T7). "Publication date" above is the date printed on the document and in its title on the listing ("31 July 2024 ... Issue 7"), stored as `issue_date`. The listing's "Published on" sometimes trails it: 2026's Iss 06 is dated 2026-04-28 and was published on 07.05.26. The listing also links the "2026 Formula 1 Sporting Regulations PU", issues 1 to 7, which hold the power unit's sporting rules only; they are left out with Section A. Each `issue_date` and SHA-256 was checked against the PDF downloaded on 2026-11-30.
- **The edition in force at a race** is chosen among the editions of the race's own season only: the one with the latest publication date on or before the race's `date_start`, ties broken by issue and then revision (2024's Issue 6 has a V1 and a V2). The season matters because the next season's first issue is published during this one: 2025's Issue 1 on 2024-07-31, 2026's Iss 01 on 2024-10-17. A race before its season's first issue has no edition, and `search_rules` answers so.
- 2026's Section A (General Provisions) is left out of V1.

**Ingestion.**
- `make ingest-rules YEAR=...` downloads each edition of the season that the raw store lacks, with the existing HTTP client, bounded and retried like the OpenF1 adapter. That client's owner is `adapters/http_client.py` (added 2026-11-30, T7), which both adapters ask for a client and a retried GET, so httpx2 keeps one importer.
- It checks the hash and stores the bytes as received in MongoDB, one document per edition, keyed by edition. A hash that differs fails the run and names the edition.
- Nothing is downloaded at request time.

**Splitting.**
- A pure domain function turns an edition's extracted text into articles, one chunk per numbered sub-article (`55.1`, `B5.10.1`), each with its number, its article's title, its page and its text. One parser handles each of the two numbering formats.
- An article longer than the embedding's useful size is split at its points (`a)`, `a.`), keeping its number.
- Text is extracted with `pypdf` in the CLI only.
- The tests use synthetic text in both formats, never the FIA's text, which is not ours to commit. Hypothesis properties check that splitting loses no text and keeps the numbers in order.
- **How the numbering is read** (added 2026-12-02, phase 6 plan T8). Checked on the manifest's 22 editions, extracted with `pypdf` 7.2.0:
  - Every page opens with a header whose last line ends in "Issue N", within its first 8 lines, in both formats; the header is dropped through that line.
  - The article headings (`55) SAFETY CAR`, `ARTICLE B5: ...`) anchor the reading, and 2026's sections (`B5.13 Safety Car (SC)`) title their rules. A number opens a rule only when it moves forward in its article and the text after it reads like a heading: a capital, a digit, a quote, a parenthesis or a point such as `a) It`. Line wraps put references at the start of a line too ("10.1 which", "40.6, the following", "B5.9 will be followed").
  - Text between a heading and its first numbered rule is a chunk with the heading's number. 2026's B5.12 (VSC) and B5.13 (Safety Car) say there when they are used.
  - A rule longer than 3000 characters (`RULE_CHUNK_MAX_CHARS`) is split at its points into parts that keep its number, so a chunk is keyed by edition, number and part. A point longer than that stays whole. A rule's p90 is 1300 to 1900 characters; 9 to 13 rules of an edition in force are split, the longest being 2024's 30.5 on tyres (10,700).
  - The appendices are left out: their text is not numbered, and 2024's Appendix 9 and 2026's Appendix B5 hold the rules of later seasons. 2026's definitions (Appendix B1) are left out with them.
  - Known limits. The struck-through text of the FIA's change marks is extracted with the rest: 2024 Issue 7's 55.11 repeats the text of 55.12. Editions never in force at a race print numbers the reading cannot follow: 2024 Issues 1 to 3 print `40 PRE-SPRINT` without its parenthesis, so articles 40 on are read into 39.8, and Issue 3 prints old and new numbers together (`5.54`); 2026 Iss 01 to 04 number B3.3's rules as B3.4's. The editions in force at a race (the first races were on 2024-03-02, 2025-03-16 and 2026-03-08, per OpenF1) are 2024 Issues 5 to 7, 2025 Issues 4 and 5 and 2026 Iss 05 to 09, and each reads with every article in order.
- **The regulations of 2023** (added 2026-12-14, phase 7 plan T3, #57). The first load of every season found no 2023 edition, so the assistant could not cite a rule at a 2023 race. The manifest now lists the FIA listing's 8 issues of the 2023 Sporting Regulations, Issue 1 (2022-07-19) to Issue 8 (2023-12-06), each hash checked against the PDF downloaded on 2026-12-14.
  - The listing links Issue 7 only as `..._2023-10-25-v2.pdf`, which is its revision 1 here. A different file at the same name without `-v2` is on fia.com too (109 pages against 108); the listing does not link it, so the manifest leaves it out.
  - Two prints of 2023 broke the reading. Issues 5 and 6 print "issue 5" and "issue 6" in their page headers, and Issues 7 and 8 print "issue 7" and "issue 8" from their first appendix on, so a header now ends in "issue N" in either case. Issues 6 to 8 print `40 PRE-SPRINT AND PRE-RACE PARC FERME` without its parenthesis, as 2024 Issues 1 to 3 do: an article heading without one now opens the article when it is the next article, in capitals, and, unlike its line in the contents list, ends in no page number.
  - Read again with both changes, the other 19 editions of 2024 to 2026, every edition in force at a race among them, split exactly as before, chunk for chunk; 2024 Issues 1 to 3 now read every article from 1 to 64 instead of stopping at 39, and the 8 editions of 2023 read every article but 41, which is void. Issue 3's old and new numbers printed together remain. `CHUNKER_VERSION` goes to 2, so the stored editions are split again; only 2024 Issues 1 to 3 changed chunks (381 embedded again), and 2025 and 2026 kept every vector.
  - The editions in force at a race of 2023 (22 races, 2023-03-05 to 2023-11-26, per OpenF1) are Issue 4 (3 races), Issue 5 (10), Issue 6 (5) and Issue 7 (4). Issues 1 to 3 were published before the season's first race and Issue 8 after its last.

**Storage and search.**
- One migration adds `rule_edition` and `rule_chunk`:
  - `rule_chunk` is keyed by edition, rule number and part, with title, page, text, a content hash, `embedding vector(1024)` and the model that embedded it. A chunk without an embedding waits for the next run. (Corrected 2026-12-07, phase 6 plan T9: T8 splits a long rule into parts that keep its number, so the number alone is not a key.)
  - What is embedded, and hashed, is the chunk's title over its text: "55.3 The car will be used" is about the safety car only under "SAFETY CAR".
  - It has an HNSW index with `vector_ip_ops`, since the vectors are normalized and inner product ranks them as cosine does.
  - Changing the model or the dimension is a new migration and a re-embedding (ADR 0002).
- `make embed YEAR=...` is a reconciling sweep, like transform and calibrate: a chunk is embedded again only when its content hash, `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION` or `CHUNKER_VERSION` changes. An edition is split again only when its manifest entry or `CHUNKER_VERSION` changed; a chunk whose content hash is unchanged keeps its vector through the new split. Vectors are saved per batch, guarded by the hash they were computed from, so a run that stops is resumed by the next, and a vector further than 1e-3 from length 1 is refused.
- Chunks are sent with `input_type` `document` and questions with `query`, within the documented batch limits.
- `search_rules` ranks the chunks of one edition by distance and keeps those whose score passes `RULES_MIN_SCORE`. That threshold is tuned on the golden questions. When none passes, the tool answers that no article matches, and the model says so (success criterion 6).
- How the search runs (added 2026-12-07, phase 6 plan T11):
  - The edition is chosen from the committed manifest, not from the editions stored, so an edition in force that was never embedded is not replaced in silence by an earlier one: it ends the answer with an internal error that names `make embed`.
  - Within the edition the ranking is exact, ties by number and part: an approximate index scan filtered to one edition can return fewer than `RULES_TOP_K` rows, since pgvector applies the filter after the index scan. The HNSW index stays for a search across editions.
  - `RULES_MIN_SCORE` starts at 0.40. On 2024 Issue 7, 9 relevant questions in English and Spanish scored their best article 0.51 to 0.67 (the right article first in each), and 5 unrelated ones 0.20 to 0.33.
  - The model writes the query in English, the regulations' language, whatever the question's.

**Voyage over HTTP, not its SDK.**
- `adapters/embeddings.py` calls Voyage's embeddings endpoint with `httpx2`, validates the response with Pydantic, and owns its rate limit, retries (on 429 and 5xx only) and timeout, as the OpenF1 adapter does.
- This changes the spec's "through its official Python SDK": the SDK brings nine dependencies, two of them a second and a third HTTP client, for one call.
- The endpoint and its fields are checked against https://docs.voyageai.com/reference/embeddings-api when the adapter is written.
- Checked on 2026-12-07 (phase 6 plan T10): up to 1000 texts and, for `voyage-4`, 320K tokens per request; vectors normalized to length 1 (the recorded answer confirms it); the reference does not promise that `data` follows the order of `input`, so the adapter orders it by `index`. `truncation` is sent as false, so a text past the context fails instead of being embedded in part. An account without a payment method is held to 3 requests and 10K tokens per minute, which a season's batches exceed; with one, the 2024 run embedded 2381 chunks of 8 editions in about 2 minutes.

**Race facts are not embedded.** ADR 0002's context and `AGENTS.md` (Model and RAG) name curated race facts with their ids as material that may be embedded. V1 embeds none, since every race fact is a row a tool reaches by its key, and only the regulations need search by meaning. ADR 0002's decision, pgvector as the store, stands.

**What the visitor sees of the regulations.**
- An `article` citation shows the cited excerpt, capped at `RULES_EXCERPT_MAX_CHARS`, the edition it comes from, and a link to the FIA's own PDF at its page (`#page=N`).
- The API never serves a PDF or an article's full text. That is quoting short, referenced extracts and deep-linking, which the terms allow.
- Whether the private index itself needs the FIA's consent stays open. If the FIA objects, `make embed` and the manifest are the only places to change.

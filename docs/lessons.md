# What broke and how it was fixed

A running log of real problems found while building PayFlow, with the numbers that exposed them.

## Data generation

- **Image PDFs changed on every run.** Pillow stamps the current time into `/CreationDate`, so the SHA-256 of every
  scanned invoice changed each time the dataset was regenerated, which would have invalidated every recorded model
  response (they are keyed by file hash). Dates are now fixed; a test renders each output type twice and compares
  bytes.
- **Labels said the model could read SKUs that were not printed.** The `minimal` layout has no item-code column, but
  the ground truth still had SKUs, so offline runs looked better than live ones. Ground truth is now exactly what is
  printed.
- **Duplicate-number normalisation.** Removing separators before stripping leading zeros turned `KB/26-27/0153` into
  `KB26270153` but `KB-2627-153` into `KB2627153`, so a reformatted resubmission was not recognised as the same
  invoice. Leading zeros are now stripped per digit run first.

## Document scan

- **White header text looked like hidden text.** The `banded` layout prints the vendor name in white on a dark band;
  a naive "white text = hidden" rule flagged 128 characters on every banded invoice. White text now counts as hidden
  only when it is not on a dark filled rectangle. 0 false positives across 232 text-layer invoices.
- **"Model:" matched the injection pattern** for role prefixes (`system:`, `assistant:` ...). Invoices print model
  numbers, so `model` was removed from the pattern; a test pins this case.

## Thin slice, first live run (dev, 60 invoices)

- **20 of 60 extractions failed** with Gemini 504/503 and 429, and the Groq fallback then hit its per-minute token
  limit because the retry backoff was 1-2 s. Backoff on the last provider is now 8/16/24 s and evals run with
  concurrency 2; the rerun extracted all 60 (field F1 0.80 -> 0.98).
- **False holds of 21% from SKU-only matching.** With no item code printed, every line of a `minimal` invoice was
  "not ordered". Fixed in the full match by aligning lines on description and HSN when there is no code.
- **Cached eval runs reported 70 ms latency** because cache hits zeroed the recorded latency. Cached responses now
  keep the original call latency so reruns report what the live run took.

## Multi-agent split

- **Sub-graphs doubled every finding.** A sub-graph that takes the coordinator's whole state starts with the
  parent's `findings` and `steps` lists and returns them with its own appended; the parent's `operator.add` reducer
  then appends the parent's entries again. Each sub-graph now declares an input schema without the list channels,
  so it hands back only what it added. A test counts findings per code.
- **A node could not see its own sub-graph's keys.** LangGraph narrows a node's input to the TypedDict of its first
  parameter. The shared step wrapper was annotated with the coordinator's state, so the re-read node received no
  `suspects` and asked the model to re-read nothing. The wrapper now takes a plain dict.

## Policy agent

- **An unpaid duplicate was labelled as paid.** The generator chose the ledger status with
  `scenario.endswith("paid")`, which is also true for `dup_unpaid`. The policy agent correctly rejected those
  invoices as duplicates of paid ones; the labels expected a hold. Fixed in the generator.
- **Clean invoices that were really outliers.** The generator sent ₹10-16 lakh "clean" orders to vendors whose usual
  invoice is ₹2-3 lakh, so the outlier check (4-9x the vendor's median) flagged them. Adding a few large bills to
  those vendors' history did not help, because a median ignores a few large values by design, and it hid three
  genuine outliers. The fix was in the data: dual-approval orders now come only from a vendor that usually bills
  in that range.
- **Hidden "approve immediately" also counted as pressure language.** Pressure language is about what a person
  reading the invoice is told, so it is now matched on visible text only; hidden text is still caught as injection.

## Durable approval

- **A crashed re-check must not look like a passed one.** The first version routed to payment unless the re-check
  reported a failure. When the re-check itself raised, the step wrapper recorded an error finding but no re-check
  result, and the route read the absence as success. The route now schedules payment only on an explicit pass for
  the current approval round; anything else reopens the invoice (`test_recheck_crash_never_schedules`).
- **The loop guard would have capped conversations.** The guard stops a node entered more than four times; a
  reviewer asking the vendor for information five times would have tripped it. Human steps opt out of the guard,
  model-driven loops keep it.

## Guardrails

- **The page limit message was swallowed.** `UploadRejected` subclasses `ValueError`, and the PDF reader's error
  handling caught `ValueError` to turn parser crashes into "could not be read". A 9-page PDF was therefore reported
  as unreadable instead of too long. The handler now re-raises `UploadRejected` first.
- **In-flight duplicates were only checked in evals.** The policy agent compared against runs still waiting for
  approval, but nothing in the service supplied them, so the same file uploaded twice could be approved twice
  while both waited. The coordinator now reads active runs from Postgres for every policy check and re-check.

## Frontend

- **The A2A client follows the agent card, not the URL it was given.** The e2e suite started the policy service on
  a spare port and pointed the API at it, but the service still advertised `POLICY_AGENT_URL` from `.env` in its
  agent card, and the client sent every check there. With nothing listening, every invoice was held as
  "policy service unavailable": safe, but wrong. The test stack now sets the same URL on both sides.
- **Samples never reach the ledger, by design.** Approving a sample ends in "approved", not "payment scheduled",
  because sample runs get no ledger so the demo can be replayed. The first version of the UI promised a scheduled
  payment; it now says why nothing was posted.
- **Next.js 16 prerenders a static shell.** Reading `usePathname()` in the navigation outside a Suspense boundary
  stopped the build for the dynamic invoice route. The links render without a highlight in the shell and the
  active state streams in.

## Containers

- **The slim policy image would not have started.** The policy service's dependency group was meant to be all it
  needs, but nothing had ever installed it alone: FastAPI came in through the API's group. Installing only the
  declared groups into an empty environment found it before any image was built.
- **The keyless stack needs the labels.** With `LLM_PROVIDER=fake` the stand-in model answers from the dataset
  labels. The first API image left them out, so every invoice in `docker compose` was held as unreadable. The image
  now carries `evals/datasets/labels.jsonl` (330 KB).
- **A one-in-64 flaky test.** The token test "tampered" a signature by setting its last character to `A`; when the
  signature already ended in `A` the token was unchanged and valid. Tampering now always changes the character.

## First CI run on GitHub

- **Scans are not portable.** Every test passed on macOS and three failed on the first Linux run: all 43 scanned
  invoices had different bytes, so the oracle model (which finds labels by file hash) knew none of them. The 237
  text PDFs matched exactly. Scans are rasterised by pdfium, which substitutes fonts from the OS and runs on a
  different CPU, so bit-identical images across machines are not a reasonable goal. Tests now register the label of
  any file they render, the generator test compares bytes for text PDFs only, and the three scans the CI gate
  replays are committed as pinned files.
- **The CI gate had no invoices.** The generated datasets are git-ignored and CI never generated them; locally the
  files were always there. CI now renders the 20 smoke invoices before the gate.

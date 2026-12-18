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

# MINI-PEKKA training strategy

## What we are training

MINI-PEKKA will be an adapter or fine-tuned checkpoint based on an existing open-weight instruct model. Its narrow task is to transform structured, sanitized learning-session evidence into grounded Obsidian Markdown. Fine-tuning teaches behavior and style; it is not a substitute for evidence capture and does not let the model recover missing steps.

Training a foundation model from scratch is out of scope. It would require far more data, compute, evaluation, and safety work than this product needs.

## Why old write-ups are not training pairs yet

An existing write-up is an output without its original input timeline. It can inform an aggregate style profile, but treating it as a supervised pair would require inventing the input and could teach the model unsupported reasoning.

New sessions produce the correct loop:

```text
captured session → generated draft → human correction → explicit approval
```

Only explicitly approved and sanitized pairs are exported.

## Stages

### 1. Prompted baseline

Use the configured Cloudflare Workers AI open-weight model in both Summary and Full Draft modes, and measure editing time against the deterministic renderer alone. Full Draft returns an editorial plan—summary, classifications, confidence, and reasons—while the renderer owns trusted structure and exact evidence. Accepted classifications are valuable supervision for the future model. The full-note training export remains available for later experiments, but a future model must not weaken this evidence-locking boundary.

### 2. Collect corrections

Record diverse rooms and challenge types. Correct hallucinations, missing context, poor grouping, excessive verbosity, and formatting problems. Do not approve examples whose source session lacks enough evidence to support the final note.

### 3. Build evaluation before training

Keep complete sessions together. A room must appear in either training or validation, never both. Evaluate at least:

- unsupported factual claims;
- command fidelity;
- omitted important findings;
- placeholder preservation;
- secret leakage;
- valid Markdown structure;
- usefulness of the Missing Information section;
- human editing time compared with the baseline.

### 4. LoRA fine-tuning

Once the dataset is large and consistent enough, choose a Cloudflare-compatible open-weight instruct model and train a small LoRA adapter. We can initially use a no-cost notebook GPU when available, but free notebook quotas are not guaranteed and should not determine the permanent model choice. The exact base model and training environment must be selected at that time because compatibility, licensing, quotas, and model availability change quickly.

Training artifacts should include:

- immutable dataset version and hashes;
- base model identifier and license;
- hyperparameters and random seed;
- adapter checkpoint;
- evaluation report;
- model card describing intended and excluded uses.

### 5. Hosted inference

Cloudflare Workers AI currently accepts compatible LoRA adapters in an open beta that is free during the beta period. If that remains suitable, upload the reviewed MINI-PEKKA adapter and replace the configured base-model ID. Otherwise, use another authenticated HTTPS OpenAI-compatible host. The model server receives placeholders, not the local reversible mapping, and has no tools or vault access.

Provider references:

- [Cloudflare LoRA adapter requirements](https://developers.cloudflare.com/workers-ai/features/fine-tunes/loras/)
- [Cloudflare Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/)

## Data quality gates

Reject a pair when:

- the corrected note contains a fact absent from the recorded session;
- placeholders have been replaced with real secrets;
- the note reproduces substantial third-party room content instead of personal learning notes;
- commands were used outside an authorized environment;
- the note was not reviewed by the user;
- the same or near-duplicate room is already present in another data split.

Fine-tuning should begin only after the prompted baseline and dataset validation tests are stable. Until then, every correction is still valuable because it improves the future dataset.

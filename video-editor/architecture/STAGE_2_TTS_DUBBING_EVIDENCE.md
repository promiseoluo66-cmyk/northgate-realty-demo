# Stage 2 Task 2.12 — TTS and dubbing feasibility

**Assessment date:** 2026-11-28  
**Decision:** Feasibility evidence complete; `tts_dubbing` remains `gated_optional`. No synthesis engine or voice is bundled or enabled.

## Engine and voice-rights findings

Piper remains the strongest local candidate to investigate, but its engine licence and voice-model rights are separate. The current `OHF-Voice/piper1-gpl` engine is GPL-3.0-or-later. Integrating or distributing that engine requires a GPL compliance review.

Piper does not grant a blanket licence over voice models. The rights arise from the specific training data and model trainer. The `MODEL_CARD` licence line covers only the voice's own dataset; for a fine-tuned voice, every upstream base model and training dataset must be followed back to a model trained from scratch. Piper describes whether a model is a derivative of training data as an unsettled legal question. Redistribution of a voice file also requires shipping its `MODEL_CARD`. These are product/legal-review requirements, not a conclusion that a model is automatically safe for every commercial use.

The official commercial-use list was refreshed in late 2026. **The exact downloaded model card must be inspected**, because several voice names stayed the same after retraining away from a restricted Lessac base; an older copy with the same filename may still be disqualified.

### Candidate shortlist for a later audio audition

These are candidates listed by Piper as having a commercially permitted training chain, not selected or accepted product voices:

| Candidate | Listed training/data status | Important condition |
|---|---|---|
| `en_US-kristin-medium` | Public domain; trained from scratch | Verify current model card and actual audio quality |
| `en_US-john-medium` | Public domain; fine-tuned from Kristin | Preserve verified chain and model card |
| `en_US-ljspeech-medium` | Public domain; trained from scratch | Verify current model card and actual audio quality |
| `en_US-norman-medium` | Public domain; trained from scratch | Verify current model card and actual audio quality |
| `en_US-joe-medium` | CC0 dataset; fine-tuned from rdh | Exact card must name the rdh base |
| `en_US-mike-medium` | CC0 dataset; fine-tuned from rdh | Exact card must name the rdh base |
| `de_DE-thorsten-medium` | CC0 dataset; fine-tuned from rdh | Only the listed medium model; older/other qualities may differ |
| `es_ES-davefx-medium` | CC0 dataset; fine-tuned from rdh | Exact card must name the rdh base |
| `fr_FR-siwis-medium` | CC BY 4.0 dataset; fine-tuned from hifi_tts_92 | Attribution for the base Hi-Fi TTS dataset is also required |
| `en_GB-cori-high` | Public domain; trained from scratch | Verify the exact high-quality model card and output quality |

CC BY candidates need attribution; CC BY-SA may add share-alike questions; Apache 2.0 requires retaining licence notices. For this zero-budget prototype, prefer an exact, verifiable CC0/public-domain chain, while still reviewing the engine's GPL obligations and the unresolved model-derivative question. Do not assume that a voice name alone identifies the permissible version.

Reject voices that are Lessac- or ryan-derived, non-commercial, undocumented, have unclear recording ownership, or have an undocumented base chain. A listed commercial-use training chain is a screening result, not legal advice or a blanket rights grant.

## Other local TTS routes screened

Piper is not the only local option. The following alternatives were screened to make the feasibility decision comparative rather than engine-specific:

| Route | Officially stated licence/capability | Unresolved rights or runtime checks |
|---|---|---|
| **Kokoro-82M** | Apache-2.0 model weights; 82 million parameters. The official v1.0 card describes eight languages and 54 voices. | The v1.0 training card explicitly lists Koniwa audio (CC BY 3.0) and SIWIS audio (CC BY 4.0). Attribution must be preserved. Check the exact model revision, language/voice files, package dependencies and model card before use. No local benchmark or human audition has been performed. |
| **MeloTTS** | Official MyShell repository is MIT-licensed and documents multilingual English variants, Spanish, French, Chinese, Japanese and Korean. Its install guide says CPU is sufficient for real-time inference. | This is the library maintainer's CPU claim, not a benchmark here. The repository acknowledges TTS/VITS/VITS2/Bert-VITS2-derived components; each bundled checkpoint, dependency and training-data licence/consent chain needs separate review. The MIT library licence alone does not clear all model/data rights. |
| **OpenVoice V2** | Official repository says V1/V2 are MIT-licensed and lists native English, Spanish, French, Chinese, Japanese and Korean. | Its distinctive workflow includes reference-based voice cloning/tone-colour transfer. This is not a default TTS candidate: only a separately approved, consent-based use of a speaker's reference recording could be considered. No cloning is in scope here. |

**Screening recommendation:** keep Piper and Kokoro-82M as the first candidates for a controlled sample comparison; keep MeloTTS as a multilingual CPU candidate pending upstream-component and training-data review. OpenVoice V2 is a separate consent-sensitive voice-transfer option, not the default dubbing engine. These are research candidates only: no model or voice has been selected, downloaded, benchmarked or enabled.



## $0 compute and hosting assessment

- Cloudflare Workers Free currently allows 10 ms CPU per request and 128 MB memory. It is not a suitable place to run neural speech synthesis.
- GitHub documents standard hosted runners for public repositories as free and unlimited; the current standard Linux runner is 4 vCPU, 16 GB RAM and 14 GB SSD. This makes an offline batch experiment possible without paid billing while the repository remains public. It does **not** demonstrate acceptable inference time, model-download/storage cost, or suitability for interactive use.
- No inference benchmark, audio-quality audition or per-language latency test has been accepted. A real sample benchmark is still required before choosing a voice or runtime.

## Acceptance gates before any enablement

1. Review the GPL engine obligations and the exact voice's `MODEL_CARD`, recording dataset rights, full fine-tuning chain and redistribution terms.
2. Select voices only after verifying the exact model files and their training base; keep required licence notices and model cards with any redistributed voice.
3. Benchmark model download size, CPU inference duration, peak memory, output duration, cache strategy and cleanup on the actual free runner.
4. Human-audition naturalness, pronunciation, accents, multilingual coverage, pacing, audio artefacts, volume and timing/alignment using representative script samples.
5. Verify private processing, retention controls, temporary-file cleanup and how generated audio is stored in the private project.
6. Generated speech must remain a separate reviewable audio asset. Require human approval before it can be mixed with or substituted for original audio.

No voice cloning, imitation of a real person's voice, automatic translation, paid API, paid fallback, trial credit, automatic dubbing or unreviewed replacement is included.

## Decision and next status

Task 2.12 is **complete as a feasibility assessment only**. `tts_dubbing` remains `gated_optional`; no runtime dependency, voice file, Worker route, model download, paid service or billing was added. Reopen only for a separately approved exact-voice audio benchmark and rights review.

## Official sources

- [Piper commercial-use list — voice candidates, model-card version check and full-chain requirements](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/COMMERCIAL_USE.md)
- [Piper voice licensing — GPL engine, model cards, base-chain and redistribution obligations](https://github.com/OHF-Voice/piper1-gpl/blob/main/docs/LICENSING.md)
- [Piper repository](https://github.com/OHF-Voice/piper1-gpl)
- [Kokoro-82M official model card](https://huggingface.co/hexgrad/Kokoro-82M)
- [MeloTTS official repository](https://github.com/myshell-ai/MeloTTS)
- [MeloTTS official CPU install guide](https://github.com/myshell-ai/MeloTTS/blob/main/docs/install.md)
- [OpenVoice V2 official repository and MIT licence](https://github.com/OpenVoice-AI/OpenVoice)
- [Cloudflare Workers limits — Free CPU and memory](https://developers.cloudflare.com/workers/platform/limits/)
- [GitHub-hosted runners — public repository free runner limits](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)
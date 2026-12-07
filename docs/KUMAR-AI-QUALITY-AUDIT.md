# Kumar AI quality audit

**Date:** 2026-12-07  
**Scope:** text conversation quality in Telegram Kumar, Kumar OS personal AI, and the Gemini request path shared with Jarviss. Image generation and code generation are outside this improvement scope.

## Confirmed weaknesses in the previous pipeline

1. **Reasoning was disabled.** The primary chat request used Gemini `generateContent` with `thinking_budget=0`, an 8-second hard timeout, temperature 0.95, and a 260-token output ceiling. That is a fast banter profile, not a general-purpose assistant profile.
2. **Only one Gemini model was attempted.** A transient model error or unavailable model immediately pushed the request into third-party provider fallback.
3. **The private-chat prompt was persona-heavy.** The character prompt, randomized aggressive style, and 35–45-word cap were applied to requests that needed explanations, comparisons, planning, and analysis.
4. **Context contained irrelevant game data.** Personal game statistics were included in every request, whether or not the user asked about Napas, authority, kebabs, or other in-game values.
5. **The main Telegram conversation did not receive web-search context.** The web search adapter was connected to Jarviss, not the regular chat handler.
6. **Kumar OS personal AI had a separate provider order.** Its helper tried Groq before Gemini, so it bypassed the main assistant's best available Gemini-first route.
7. **Memory retrieval is still lexical.** Archive lookup uses truncated word stems and overlap rather than semantic retrieval. This remains a separate quality limitation and should be addressed with a private per-user retrieval layer and evaluation set.\n8. **The Kumar Core Groq fallback had obsolete model IDs.** It rejected GPT-OSS 120B/20B even though Groq currently documents both as production models, while its fallback defaults included older Llama 3.1/3.3 model IDs that Groq says were deprecated for developer/free usage in August 2026.

## Changes in this patch

- Uses Gemini Interactions API for text requests, with stateless `store=False` calls. The old GenerateContent path remains for screen-image input and SDK compatibility.
- Selects a request profile: low reasoning for greetings and short group banter, medium for ordinary questions, high for analysis, and extra-high for explicit full audits/deep analysis. Output budgets and timeouts now scale with task complexity.
- Tries the preferred/best available Gemini model and one supported fallback model before third-party fallbacks.
- Does not automatically select paid-only Gemini 4 Carbon/Neon models. Default selection remains cost-conscious; setting `GEMINI_TEXT_MODEL` explicitly opts into a chosen model/tier (for example `gemini-4-neon`).
- Gives private Telegram chats an assistant-first prompt: accuracy, context, useful answers, no artificial word cap, no forced slang, no image generation, and no code generation. Kumar OS text-command routes for drawing and the `.пик` shortcut are explicitly refused before reaching the image generator; standalone Media Studio stays separate. Group chats retain the Kumar character.
- Adds conditional DuckDuckGo/Bing RSS search context to regular Telegram chat for explicit web searches and likely current facts. Search failure is passed as a caveat instead of blocking the entire assistant response.
- Adds game statistics to the prompt only when the user asks for them, and keeps a smaller recent conversation window.
- Routes Kumar OS personal AI through the shared Gemini-first adaptive assistant before its compatibility provider fallbacks.
- Replaces raw archive overlap with a dependency-free BM25-style local ranker, including Russian/English normalization, inverse-document-frequency weighting, query coverage and phrase boosts. Retrieval remains scoped to the current chat; recent active messages are excluded from the old-message pool.\\n- Adds deterministic tests for task classification, model ranking, thinking configuration, archive retrieval, and fallback model IDs.\n- Refreshes Kumar Core's Groq fallback list to current supported GPT-OSS production IDs and removes the retired Llama IDs. These Groq fallbacks are billed models, not guaranteed free-tier capacity.

## Important limits

- This improves the request pipeline; it does not guarantee parity with every Gemini app experience. Google currently marks Gemini 4 Hydrogen as available on the free API tier, while Gemini 4 Neon and Carbon are not available on the Free tier. Paid frontier-model access requires an explicitly configured model and a billable API tier.
- CI tests can validate code paths and deterministic routing, but cannot prove production API quotas, the host's network access, or the real quality of live model responses.
- Jarviss streaming still has a separate legacy streaming implementation. Its output should be migrated and tested separately rather than risking voice streaming in the same patch.
- True embedding-based semantic memory is not implemented. The new ranker is a stronger lexical retrieval baseline; measured retrieval quality, source ranking, and a live prompt/model evaluation benchmark remain follow-up work.

## Verification plan

1. CI: Python compilation and the existing Kumar Core/web-search tests, plus the new chat-quality tests.
2. Runtime: test a short greeting, a normal explanation, a multi-part comparison, an explicit web search, a personal-memory question, and a game-stat question.
3. Record response latency, model selected, mode/thinking level, token usage where exposed, and whether the answer actually satisfies the prompt.
4. Do not mark the patch as production-verified until the live bot responds successfully on the deployment host.

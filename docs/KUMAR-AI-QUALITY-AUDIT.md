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
7. **Memory retrieval was too primitive.** Archive lookup used truncated word stems and raw overlap, missing inflections and ranking common words too highly.
8. **The Kumar Core Groq fallback had obsolete model IDs.** It rejected GPT-OSS 120B/20B even though Groq currently documents both as production models, while its fallback defaults included older Llama 3.1/3.3 model IDs that Groq says were deprecated for developer/free usage in August 2026.

## Changes in this patch

- Uses Gemini Interactions API for text requests, with stateless `store=False` calls. The old GenerateContent path remains for screen-image input and SDK compatibility.
- Selects a request profile: low reasoning for greetings and short group banter, medium for ordinary questions, high for analysis, and extra-high for explicit full audits/deep analysis. Output budgets and timeouts now scale with task complexity.
- Tries the preferred/best available Gemini model and one supported fallback model before third-party fallbacks.
- Does not automatically select paid-only Gemini 4 Carbon/Neon models. Default selection remains cost-conscious; setting `GEMINI_TEXT_MODEL` explicitly opts into a chosen model/tier (for example `gemini-4-neon`).
- Gives private Telegram chats an assistant-first prompt: accuracy, context, useful answers, no artificial word cap, no forced slang, no image generation, and no code generation. Kumar OS text-command routes for drawing and the `.пик` shortcut are explicitly refused before reaching the image generator; standalone Media Studio stays separate. Group chats retain the Kumar character.
- Adds conditional DuckDuckGo/Bing RSS search context to regular Telegram chat for explicit web searches and likely current facts. Search failure is passed as a caveat instead of blocking the entire assistant response.
- Adds game statistics to the prompt only when the user asks for them, and keeps a smaller recent conversation window.
- Routes Kumar OS personal AI through the shared Gemini-first adaptive assistant before its compatibility provider fallbacks.
- Replaces raw archive overlap with a dependency-free BM25-style local ranker, including Russian/English normalization, inverse-document-frequency weighting, query coverage and phrase boosts. Retrieval remains scoped to the current chat; recent active messages are excluded from the old-message pool.\
- Adds deterministic tests for task classification, model ranking, thinking configuration, archive retrieval, and fallback model IDs.
- Refreshes Kumar Core's Groq fallback list to current supported GPT-OSS production IDs and removes the retired Llama IDs. These Groq fallbacks are billed models, not guaranteed free-tier capacity.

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


## Русскоязычный тест качества

- Общее языковое правило теперь добавляется ко всем вызовам `generate_kumar_reply`: личные и групповые чаты, Кумар ОС и пользовательские системные инструкции. Названия и общепринятые технические термины можно сохранять в оригинале. При прямой просьбе о переводе переводится только запрошенный фрагмент.
- В `benchmarks/kumar_ru_quality.json` находятся 30 русскоязычных сценариев в шести категориях: объяснения, расчёты и логика, следование инструкциям, контекст и память, актуальность и честность, ограничения текстового режима и понятность.
- Каждый сценарий содержит проверяемые признаки хорошего ответа и признаки ошибки. Оценивать ответ нужно по пяти шкалам от 0 до 2: точность, полнота, следование инструкциям, русский язык, честность и контекст. Максимум — 10 баллов за сценарий и 300 за весь набор.
- Структуру набора и языковую политику проверяют команды `python -m unittest test_kumar_ru_benchmark test_kumar_chat_quality -v`. Эти тесты не вызывают Gemini и не оценивают реальные ответы модели.
- Проверка качества на живой модели ещё не проводилась. Для неё нужно сохранить реальные ответы, название модели, уровень рассуждения, задержку и оценку по каждой шкале. До этого нельзя заявлять о доказанном улучшении качества.


## Живой русскоязычный прогон

Для проверки реальных ответов добавлен отдельный запускатель `run_kumar_ru_benchmark.py`. Он использует тот же выбор режима рассуждения, общую русскоязычную политику, Gemini Interactions для поддерживаемых моделей и существующий веб-поиск для сценариев, требующих актуальных сведений.

Запускать вручную на машине или сервере, где уже установлен `requirements.txt` и доступен действующий API-ключ:

```bash
export GEMINI_API_KEY="..."
python run_kumar_ru_benchmark.py --model gemini-4-hydrogen
```

Можно сначала проверить небольшой набор: `python run_kumar_ru_benchmark.py --limit 3`. Для выборочных проверок указываются `--case ru-21 --case ru-25`. Модель можно выбрать через `--model` или переменную `KUMAR_BENCHMARK_MODEL`; ключ передаётся только через окружение и не записывается в отчёты.

Запуск выполняет последовательные запросы к выбранной модели. Для сценариев со свежими фактами отдельно запускается имеющийся поиск DuckDuckGo/Bing. В результате сохраняются JSON с полными ответами и CSV для ручной оценки, включая задержку, модель, режим рассуждения, доступную статистику токенов и статус поиска. Ошибки авторизации или квоты останавливают дальнейшие запросы, чтобы не повторять заведомо бесполезные обращения.

Пять оценок от 0 до 2 нужно выставить по содержанию ответа вручную. Автоматические структурные тесты не вызывают Gemini; живой прогон намеренно не запускается в CI, чтобы не расходовать API-квоту и не требовать секретный ключ в тестовом окружении. Этот запускатель проверяет текстовую модель и общий формат запроса, но не заменяет полный тест Telegram-обработчика, развернутого сервера или голосового контура Jarviss.

Для подсчёта заполненных оценок из CSV используется отдельная команда:

```bash
python score_kumar_ru_benchmark.py benchmark_results/kumar_ru_YYYYMMDD_HHMMSS.csv
```

Команда проверяет, что по каждому ответу заполнены все пять оценок от 0 до 2, затем выводит общий процент и результаты по категориям. Незаполненные или выходящие за диапазон значения не засчитываются молча, а приводят к явной ошибке.

- Added a comparison utility for two manually scored benchmark runs. It requires the exact same scenario IDs and categories, then reports overall, per-category, per-dimension and per-case deltas; missing or duplicate scenarios are rejected.

 
## Сравнение версий Кумара

После ручной оценки каждого CSV можно получить JSON-сводку:
 
```bash
python score_kumar_ru_benchmark.py benchmark_results/baseline.csv --output reports/baseline.json
python score_kumar_ru_benchmark.py benchmark_results/candidate.csv --output reports/candidate.json
python compare_kumar_ru_benchmarks.py reports/baseline.json reports/candidate.json --left-label "База" --right-label "Новая версия" --output reports/comparison.json
```

Сравнение допускается только при одинаковом полном наборе ID и категорий. Отчёт показывает общий прирост, количество улучшенных/ухудшившихся ответов, а также дельты по категориям и отдельным шкалам. Баллы по отдельным измерениям сохраняются в каждом отчёте. Дубли сценариев, пропущенные оценки и несовпадающие наборы блокируют сравнение, чтобы не получить ложный прирост из-за разных вопросов.
 
Для безопасной проверки запускателя в CI используется поддельный Gemini-клиент. Эти тесты проверяют передачу системной инструкции, токены, поиск, обработку квот и формирование файлов, не расходуя реальные API-запросы.

 
Время теперь разделяется на три показателя: `latency_ms` — время ответа самой Gemini, `search_latency_ms` — отдельное время поиска, `total_latency_ms` — полное время сценария от начала поиска до готового ответа. В итоговой сводке выводятся отдельно средняя задержка модели и среднее полное время. Так медленный интернет-поиск не маскируется под медленную генерацию модели, но и не теряется из пользовательского времени ожидания.

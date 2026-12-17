Provider response fixtures. Each one follows the response shape in the
vendor's official documentation (read 2026-12-17); none is a recorded live
response. URLs use the reserved `.example` domain.

- `openai_responses_web_search.json`: OpenAI Responses API with the
  `web_search` tool and `include: ["web_search_call.action.sources"]`.
- `gemini_google_search.json`: Gemini `generateContent` with the
  `google_search` tool (groundingMetadata).
- `perplexity_agent_web_search.json`: Perplexity Agent API (`/v1/agent`)
  with the `web_search` tool.

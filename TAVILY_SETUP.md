# Tavily web search in ALBA 2.0

Set `TAVILY_API_KEY` in Streamlit Secrets (never commit credentials). Existing Cloudflare credentials remain unchanged.

Search modes: Legal research (existing default), Web search (explicit public query), Auto (opt-in keyword-based search), Normal chat (no online retrieval). One basic Tavily request per applicable turn; no uploads, long prompts or full chat history are transmitted. Search excerpts and links are not full-text legal verification. The privacy filter is heuristic and only public or synthetic inputs are permitted.

Run `python -m unittest discover -s tests -p test_web_search.py` for mocked tests. With a valid key, choose Web search and ask a public standalone question under 400 characters. Check [W1] citations and Web sources in the Sources panel.

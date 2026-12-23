"""Existing stock LiteLLM proxy, wrapped only for approved Groq overflow."""
from litellm.proxy.proxy_server import app as stock_app
from groq_overflow_retry import OneGroqOversizeFallback

app = OneGroqOversizeFallback(stock_app)

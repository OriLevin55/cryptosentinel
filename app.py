"""
CryptoSentinel — AI-Powered Crypto News Sentiment Tracker
Flask backend that fetches crypto news via NewsAPI and analyzes
sentiment with the Claude API (Anthropic).
"""

import os
import json
from datetime import datetime, timezone

from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv
import requests
import anthropic

load_dotenv()

app = Flask(__name__)

NEWS_API_KEY = os.getenv("NEWS_API_KEY")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

SYMBOL_NAMES = {
    "BTC": "Bitcoin",
    "ETH": "Ethereum",
    "SOL": "Solana",
    "DOGE": "Dogecoin",
    "XRP": "Ripple",
    "ADA": "Cardano",
    "DOT": "Polkadot",
    "AVAX": "Avalanche",
    "MATIC": "Polygon",
    "LINK": "Chainlink",
    "SHIB": "Shiba Inu",
    "LTC": "Litecoin",
    "UNI": "Uniswap",
    "ATOM": "Cosmos",
    "FIL": "Filecoin",
}


def _resolve_query(symbol: str) -> str:
    """Build a NewsAPI search query for the given crypto symbol."""
    name = SYMBOL_NAMES.get(symbol.upper(), symbol.upper())
    return f"{name} {symbol.upper()} cryptocurrency"


def _time_ago(published_at: str) -> str:
    """Return a human-readable 'X ago' string from an ISO timestamp."""
    try:
        pub = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        delta = datetime.now(timezone.utc) - pub
        seconds = int(delta.total_seconds())
        if seconds < 60:
            return "just now"
        if seconds < 3600:
            m = seconds // 60
            return f"{m}m ago"
        if seconds < 86400:
            h = seconds // 3600
            return f"{h}h ago"
        d = seconds // 86400
        return f"{d}d ago"
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# News fetching
# ---------------------------------------------------------------------------

def fetch_news(symbol: str) -> list[dict]:
    """Fetch up to 20 recent news articles from NewsAPI."""
    query = _resolve_query(symbol)
    url = "https://newsapi.org/v2/everything"
    params = {
        "q": query,
        "language": "en",
        "sortBy": "publishedAt",
        "pageSize": 20,
        "apiKey": NEWS_API_KEY,
    }
    resp = requests.get(url, params=params, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    if data.get("status") != "ok":
        raise ValueError(data.get("message", "NewsAPI returned an error"))

    articles = []
    for art in data.get("articles", []):
        # Skip removed / placeholder articles
        if art.get("title") in ("[Removed]", None):
            continue
        articles.append({
            "title": art["title"],
            "description": art.get("description") or "",
            "source": art.get("source", {}).get("name", "Unknown"),
            "url": art.get("url", "#"),
            "publishedAt": art.get("publishedAt", ""),
            "timeAgo": _time_ago(art.get("publishedAt", "")),
        })
    return articles


# ---------------------------------------------------------------------------
# Sentiment analysis via Claude API
# ---------------------------------------------------------------------------

def analyze_sentiment(articles: list[dict]) -> list[dict]:
    """Send articles to Claude for sentiment analysis and return enriched list."""
    if not articles:
        return []

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)

    # Build a single prompt with all headlines for efficiency
    headlines_block = "\n".join(
        f'{i + 1}. "{a["title"]}"' for i, a in enumerate(articles)
    )

    message = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=2048,
        messages=[
            {
                "role": "user",
                "content": (
                    "You are a crypto market sentiment analyst. Analyze each headline below "
                    "and return ONLY a JSON array (no markdown, no explanation). Each element "
                    "must have: {\"index\": <1-based>, \"sentiment\": \"Positive\"|\"Negative\"|\"Neutral\", "
                    "\"confidence\": <integer 0-100>}.\n\n"
                    f"Headlines:\n{headlines_block}"
                ),
            }
        ],
    )

    raw = message.content[0].text.strip()
    # Strip markdown code fences if present
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1]
        if raw.endswith("```"):
            raw = raw[: raw.rfind("```")]
        raw = raw.strip()

    results = json.loads(raw)

    # Merge sentiment data back into articles
    sentiment_map = {r["index"]: r for r in results}
    for i, art in enumerate(articles):
        s = sentiment_map.get(i + 1, {})
        art["sentiment"] = s.get("sentiment", "Neutral")
        art["confidence"] = s.get("confidence", 50)

    return articles


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/analyze", methods=["POST"])
def analyze():
    symbol = (request.json or {}).get("symbol", "").strip().upper()

    if not symbol or len(symbol) > 10:
        return jsonify({"error": "Please enter a valid crypto symbol (e.g. BTC, ETH, SOL)."}), 400

    if not NEWS_API_KEY:
        return jsonify({"error": "NEWS_API_KEY is not configured on the server."}), 500

    if not ANTHROPIC_API_KEY:
        return jsonify({"error": "ANTHROPIC_API_KEY is not configured on the server."}), 500

    try:
        articles = fetch_news(symbol)
    except requests.exceptions.RequestException as exc:
        return jsonify({"error": f"Failed to fetch news: {exc}"}), 502
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 502

    if not articles:
        return jsonify({"error": f"No recent news articles found for {symbol}."}), 404

    try:
        articles = analyze_sentiment(articles)
    except (json.JSONDecodeError, anthropic.APIError) as exc:
        return jsonify({"error": f"Sentiment analysis failed: {exc}"}), 502

    # Compute summary stats
    pos = sum(1 for a in articles if a["sentiment"] == "Positive")
    neg = sum(1 for a in articles if a["sentiment"] == "Negative")
    neu = sum(1 for a in articles if a["sentiment"] == "Neutral")
    total = len(articles)

    # Overall score: 0 (all negative) – 100 (all positive)
    if total:
        overall = round(
            (pos * 100 + neu * 50 + neg * 0) / total
        )
    else:
        overall = 50

    return jsonify({
        "symbol": symbol,
        "overall": overall,
        "positive": pos,
        "negative": neg,
        "neutral": neu,
        "total": total,
        "articles": articles,
    })


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(debug=True, port=5000)

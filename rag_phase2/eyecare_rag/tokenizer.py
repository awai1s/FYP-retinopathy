from __future__ import annotations
import re

# Small English stopword list; retain clinical terms and abbreviations such as DR, A1C and DME.
STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "by", "can",
    "did", "do", "does", "for", "from", "had", "has", "have", "how", "i", "if",
    "in", "into", "is", "it", "its", "may", "might", "of", "on", "or", "should",
    "that", "the", "their", "them", "there", "these", "this", "to", "was", "what",
    "when", "which", "who", "why", "will", "with", "would", "you", "your"
}
TOKEN_RE = re.compile(r"[\w]+", flags=re.UNICODE)


def tokenize(text: str) -> list[str]:
    tokens = [token.casefold() for token in TOKEN_RE.findall(text or "")]
    return [token for token in tokens if token not in STOPWORDS and (len(token) > 1 or token.isdigit())]

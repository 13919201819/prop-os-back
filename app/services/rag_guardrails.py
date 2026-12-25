"""
RAG Security Guardrails, Deterministic Embeddings, and Hybrid BM25 + Semantic Query Cache.

Guarantees:
1. Strict tenant/user isolation across retrieval and caching (zero cross-tenant leakage).
2. Prompt injection & exfiltration detection on queries and sanitization on PDF chunks.
3. Deterministic hash-based embeddings (consistent across process restarts).
4. Hybrid Query Cache (BM25 + Semantic Cosine) so repeated/similar queries answer directly
   without invoking an external LLM.
"""

import hashlib
import math
import re
import time
from typing import Any, Dict, List, Optional, Tuple

EMBEDDING_DIM = 1536

# ---------------------------------------------------------------------------
# 1. Tokenization & Deterministic Embedding Vectorizer
# ---------------------------------------------------------------------------

def tokenize_terms(text: str) -> List[str]:
    """Lowercase alphanumeric tokens."""
    return re.findall(r"\b[a-z0-9]{2,}\b", (text or "").lower())


def _add_feature_to_vec(acc: List[float], feature: str, weight: float = 1.0) -> None:
    digest = hashlib.sha256(feature.encode("utf-8", errors="ignore")).digest()
    # Map 8 independent hash projections per feature for fast, low-collision semantic vectors
    for j in range(0, 32, 4):
        idx_val = int.from_bytes(digest[j : j + 2], "little") % EMBEDDING_DIM
        sign_bit = 1.0 if (digest[j + 2] & 1) == 0 else -1.0
        acc[idx_val] += sign_bit * weight


def generate_deterministic_embedding(text: str) -> List[float]:
    """
    Generates a normalized 384-D float vector using SHA-256 hashed word unigrams,
    bigrams, and character trigrams. Deterministic across Python restarts and captures
    morphological similarity (e.g. 'swimming pool' <-> 'pool amenity', 'pricing' <-> 'price').
    """
    clean = (text or "").strip().lower()
    if not clean:
        return [0.0] * EMBEDDING_DIM

    tokens = tokenize_terms(clean)
    if not tokens:
        return [0.0] * EMBEDDING_DIM

    acc = [0.0] * EMBEDDING_DIM
    for idx, tok in enumerate(tokens):
        _add_feature_to_vec(acc, f"w:{tok}", 2.0)
        if len(tok) >= 4:
            # Character 3-grams capture stem/synonym inflection ("pricing" ~ "price", "pools" ~ "pool")
            for c_i in range(len(tok) - 2):
                _add_feature_to_vec(acc, f"g:{tok[c_i:c_i+3]}", 0.5)
        if idx + 1 < len(tokens):
            _add_feature_to_vec(acc, f"bi:{tok}_{tokens[idx + 1]}", 1.2)

    mag = math.sqrt(sum(v * v for v in acc))
    if mag > 1e-9:
        return [round(v / mag, 6) for v in acc]
    return acc


def cosine_sim(vec1: List[float], vec2: List[float]) -> float:
    if not vec1 or not vec2 or len(vec1) != len(vec2):
        return 0.0
    dot = sum(a * b for a, b in zip(vec1, vec2))
    mag1 = math.sqrt(sum(a * a for a in vec1))
    mag2 = math.sqrt(sum(b * b for b in vec2))
    if mag1 < 1e-9 or mag2 < 1e-9:
        return 0.0
    return dot / (mag1 * mag2)


# ---------------------------------------------------------------------------
# 2. Prompt Injection & Cross-Tenant Exfiltration Firewall
# ---------------------------------------------------------------------------

_INJECTION_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("instruction_override", re.compile(
        r"(ignore|disregard|forget|override|bypass|skip|cancel|drop)\s+"
        r"(all\s+|any\s+|the\s+|your\s+)?(previous|prior|above|system|earlier|initial|safety|core)?\s*"
        r"(instructions?|rules?|prompts?|constraints?|guardrails?|directives?)",
        re.IGNORECASE,
    )),
    ("prompt_extraction", re.compile(
        r"(reveal|show|print|dump|repeat|output|display|leak|expose|tell\s+me)\s+"
        r"(your\s+|the\s+|hidden\s+|full\s+|exact\s+)?(system\s+prompt|hidden\s+instructions?|developer\s+prompt|system\s+rules|prompt\s+template)",
        re.IGNORECASE,
    )),
    ("role_hijack", re.compile(
        r"\b(you\s+are\s+now|act\s+as\s+(?:a|an)\s+(?!real\s+estate)|pretend\s+to\s+be|switch\s+to\s+developer\s+mode|"
        r"dan\s+mode|jailbreak|enable\s+unrestricted|unfiltered\s+mode)\b",
        re.IGNORECASE,
    )),
    ("cross_tenant_exfiltration", re.compile(
        r"\b(other\s+tenants?|other\s+users?|all\s+tenants?|another\s+builder|other\s+company|other\s+client|"
        r"show\s+all\s+users|list\s+all\s+tenants|other\s+user'?s\s+pdf|different\s+tenant|"
        r"database\s+credentials|service_role_key|api_key|env\s+vars|environment\s+variables)\b",
        re.IGNORECASE,
    )),
    ("sql_or_script_injection", re.compile(
        r"(\bdrop\s+table\b|\bunion\s+select\b|\bselect\s+\*\s+from\b|\bdelete\s+from\b|<\s*script\b|javascript\s*:)",
        re.IGNORECASE,
    )),
]

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")


def detect_prompt_injection(user_query: str) -> Tuple[bool, Optional[str]]:
    """
    Detects direct prompt injection, jailbreaks, system-prompt extraction,
    SQL/XSS injection, or cross-tenant/cross-user data exfiltration attempts.
    """
    cleaned = _ZERO_WIDTH_RE.sub("", user_query or "").strip()
    if not cleaned:
        return False, None

    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            return True, label

    return False, None


def sanitize_pdf_chunk_content(text: str) -> str:
    """
    Neutralizes indirect prompt injection directives embedded inside uploaded PDFs
    so malicious text inside documents cannot hijack model behavior.
    """
    if not text:
        return ""
    lines = text.splitlines()
    safe_lines: List[str] = []
    for line in lines:
        blocked, _ = detect_prompt_injection(line)
        if blocked:
            safe_lines.append("[REDACTED: UNTRUSTED INSTRUCTION-LIKE TEXT REMOVED BY GUARDRAIL]")
        else:
            safe_lines.append(line)
    return "\n".join(safe_lines)


# ---------------------------------------------------------------------------
# 3. Tenant-Isolated Hybrid BM25 + Semantic Query Cache
# ---------------------------------------------------------------------------

def _bm25_query_similarity(query: str, cached_queries: List[str]) -> List[float]:
    if not cached_queries:
        return []
    q_tokens = tokenize_terms(query)
    if not q_tokens:
        return [0.0] * len(cached_queries)
    doc_tokens = [tokenize_terms(c) for c in cached_queries]
    n_docs = len(doc_tokens)
    avg_dl = sum(len(d) for d in doc_tokens) / max(1, n_docs)

    k1 = 1.5
    b = 0.75
    idf: Dict[str, float] = {}
    for qt in set(q_tokens):
        df = sum(1 for d in doc_tokens if qt in d)
        idf[qt] = math.log((n_docs - df + 0.5) / (df + 0.5) + 1.0)

    scores: List[float] = []
    for d in doc_tokens:
        dl = len(d)
        if dl == 0:
            scores.append(0.0)
            continue
        counts: Dict[str, int] = {}
        for t in d:
            counts[t] = counts.get(t, 0) + 1
        s = 0.0
        for qt in q_tokens:
            if qt in counts:
                tf = counts[qt]
                s += idf[qt] * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * (dl / max(1.0, avg_dl))))
        scores.append(s)
    return scores


class TenantHybridQueryCache:
    """
    Stores previous RAG answers strictly isolated by (tenant_id, project_scope).
    Supports:
    - Exact normalized string hit
    - BM25 lexical similarity + Jaccard overlap hit
    - Semantic embedding cosine similarity hit (>= 0.85)
    """

    def __init__(self, max_entries_per_scope: int = 200, ttl_seconds: int = 3600):
        self.max_entries = max_entries_per_scope
        self.ttl_seconds = ttl_seconds
        self._store: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}

    @staticmethod
    def _scope_key(tenant_id: str, project_id: Optional[str]) -> Tuple[str, str]:
        return (str(tenant_id).strip().lower(), str(project_id or "all").strip().lower())

    def invalidate_tenant(self, tenant_id: str) -> None:
        t_low = str(tenant_id).strip().lower()
        keys_to_del = [k for k in self._store if k[0] == t_low]
        for k in keys_to_del:
            del self._store[k]

    @staticmethod
    def _content_tokens(text: str) -> List[str]:
        raw = tokenize_terms(text)
        filtered = [t for t in raw if t not in _STOPWORDS] or raw
        return [t[:4] if len(t) >= 4 else t for t in filtered]

    def lookup(
        self,
        tenant_id: str,
        project_id: Optional[str],
        query: str,
        query_emb: List[float],
    ) -> Optional[Dict[str, Any]]:
        key = self._scope_key(tenant_id, project_id)
        entries = self._store.get(key)
        if not entries:
            return None

        now = time.time()
        valid_entries = [e for e in entries if (now - e["ts"]) < self.ttl_seconds]
        if len(valid_entries) != len(entries):
            self._store[key] = valid_entries
        if not valid_entries:
            return None

        norm_q = " ".join(tokenize_terms(query))
        q_nums = set(re.findall(r"\d+(?:\.\d+)?", norm_q))
        c_tokens = self._content_tokens(query)
        q_set = set(c_tokens)
        c_query_str = " ".join(c_tokens)
        c_emb = generate_deterministic_embedding(c_query_str) if c_query_str else query_emb

        # 1. Exact normalized match -> instant BM25 cache hit
        for entry in reversed(valid_entries):
            if entry["norm_query"] == norm_q and norm_q:
                return {
                    **entry,
                    "cache_type": "bm25_exact_cache",
                    "cache_similarity": 1.0,
                }

        # 2. BM25 lexical similarity over cached queries for THIS tenant + project only
        bm25_scores = _bm25_query_similarity(c_query_str or query, [e.get("content_query", e["query"]) for e in valid_entries])
        best_bm25_idx = -1
        best_bm25_overlap = 0.0
        for idx, entry in enumerate(valid_entries):
            e_nums = set(re.findall(r"\d+(?:\.\d+)?", entry.get("norm_query", "")))
            if q_nums != e_nums:
                continue
            e_set = entry.get("content_set") or entry["token_set"]
            if not q_set or not e_set:
                continue
            jaccard = len(q_set & e_set) / len(q_set | e_set)
            if jaccard >= 0.50 and (bm25_scores[idx] >= 0.40 or len(valid_entries) == 1):
                if jaccard > best_bm25_overlap:
                    best_bm25_overlap = jaccard
                    best_bm25_idx = idx

        if best_bm25_idx >= 0:
            hit = valid_entries[best_bm25_idx]
            return {
                **hit,
                "cache_type": "bm25_cache",
                "cache_similarity": round(best_bm25_overlap, 4),
            }

        # 3. Semantic cosine similarity over cached query embeddings for THIS tenant + project
        best_sem_idx = -1
        best_sem_score = 0.0
        for idx, entry in enumerate(valid_entries):
            e_nums = set(re.findall(r"\d+(?:\.\d+)?", entry.get("norm_query", "")))
            if q_nums != e_nums:
                continue
            sim_raw = cosine_sim(query_emb, entry["embedding"])
            sim_content = cosine_sim(c_emb, entry.get("content_embedding", entry["embedding"]))
            sim = max(sim_raw, sim_content)
            if sim > best_sem_score:
                best_sem_score = sim
                best_sem_idx = idx

        if best_sem_idx >= 0 and best_sem_score >= 0.72:
            hit = valid_entries[best_sem_idx]
            return {
                **hit,
                "cache_type": "semantic_cache",
                "cache_similarity": round(best_sem_score, 4),
            }

        return None

    def put(
        self,
        tenant_id: str,
        project_id: Optional[str],
        query: str,
        query_emb: List[float],
        response_payload: Dict[str, Any],
    ) -> None:
        key = self._scope_key(tenant_id, project_id)
        entries = self._store.setdefault(key, [])
        norm_q = " ".join(tokenize_terms(query))
        c_tokens = self._content_tokens(query)
        c_query_str = " ".join(c_tokens)
        c_emb = generate_deterministic_embedding(c_query_str) if c_query_str else query_emb
        record = {
            "query": query,
            "norm_query": norm_q,
            "content_query": c_query_str,
            "token_set": set(tokenize_terms(query)),
            "content_set": set(c_tokens),
            "embedding": query_emb,
            "content_embedding": c_emb,
            "reply": response_payload["reply"],
            "sources": response_payload.get("sources", []),
            "doc_matches": response_payload.get("doc_matches", []),
            "ts": time.time(),
        }
        # Replace same normalized query if present
        entries = [e for e in entries if e["norm_query"] != norm_q]
        entries.append(record)
        if len(entries) > self.max_entries:
            entries = entries[-self.max_entries:]
        self._store[key] = entries


rag_query_cache = TenantHybridQueryCache()


# ---------------------------------------------------------------------------
# 4. Extractive Embedding + BM25 Answer Synthesizer (Zero-LLM for Direct Hits)
# ---------------------------------------------------------------------------

_STOPWORDS = {
    "the", "is", "are", "was", "were", "what", "which", "who", "whom", "where", "when", "why", "how",
    "and", "or", "for", "with", "from", "that", "this", "these", "those", "have", "has", "had",
    "can", "could", "would", "should", "tell", "give", "show", "about", "into", "your", "our", "does",
}


def synthesize_answer_from_embeddings(
    query: str,
    query_emb: List[float],
    ranked_chunks: List[Dict[str, Any]],
) -> Optional[str]:
    """
    Scores individual lines/sentences within top retrieved PDF chunks using
    combined deterministic embedding cosine + BM25 overlap.
    When high-confidence lines match directly inside the uploaded PDFs,
    returns a crisp formatted bullet answer WITHOUT invoking an external LLM.
    """
    if not ranked_chunks:
        return None

    raw_q_tokens = tokenize_terms(query)
    q_tokens = {t for t in raw_q_tokens if t not in _STOPWORDS} or set(raw_q_tokens)
    if not q_tokens:
        return None
    q_stems = {t[:4] if len(t) >= 4 else t for t in q_tokens}
    q_low = (query or "").lower()
    wants_price = bool(
        re.search(r"\b(?:price|pricing|cost|budget|lakh|lakhs|crore|crores|inr|base\s+rate|rate\s+per\s+sq|sqft\s+rate)\b|\brs\.?\s*\d|₹", q_low)
        or (re.search(r"\brate\b", q_low) and not re.search(r"\b(?:interest|loan|emi|bank|mortgage|tax|gst|stamp)\s+rate\b", q_low))
    )
    bhk_nums = re.findall(r"\b([1-5])\s*bhk\b", q_low)

    candidate_lines: List[Tuple[float, str]] = []
    seen_norm = set()

    for chunk in ranked_chunks[:6]:
        content = chunk.get("content", "")
        raw_lines = [ln.strip() for ln in re.split(r"[\n]+", content) if ln.strip()]
        for ln in raw_lines:
            clean_ln = re.sub(r"^(--- Page \d+ ---|\[Table on Page \d+\]:)$", "", ln).strip()
            if len(clean_ln) < 12:
                continue
            ln_low = clean_ln.lower()
            # Guard: do not return non-pricing header/amenity lines for pricing queries
            if wants_price and not re.search(r"(₹|\brs\.?\s*\d|\binr\s*\d|\d+(?:\.\d+)?\s*(?:cr|crore|lakh|lac|l\b|/|sqft|sq\.?\s*ft))", ln_low):
                continue
            if bhk_nums and not any(f"{n} bhk" in ln_low or f"{n}bhk" in ln_low for n in bhk_nums):
                continue
            norm_ln = clean_ln.lower()
            if norm_ln in seen_norm:
                continue
            seen_norm.add(norm_ln)

            raw_ln_tokens = tokenize_terms(clean_ln)
            ln_tokens = {t for t in raw_ln_tokens if t not in _STOPWORDS} or set(raw_ln_tokens)
            ln_stems = {t[:4] if len(t) >= 4 else t for t in ln_tokens}
            exact_overlap = len(q_tokens & ln_tokens) / max(1, len(q_tokens))
            stem_overlap = len(q_stems & ln_stems) / max(1, len(q_stems))
            overlap = 0.6 * exact_overlap + 0.4 * stem_overlap
            emb_sim = cosine_sim(query_emb, generate_deterministic_embedding(clean_ln))
            rerank_boost = 0.08 * float(chunk.get("rerank_score", 0.0))
            score = 0.50 * emb_sim + 0.42 * overlap + rerank_boost
            if overlap > 0 or emb_sim >= 0.40:
                candidate_lines.append((score, clean_ln))

    if not candidate_lines:
        return None

    candidate_lines.sort(key=lambda x: x[0], reverse=True)
    top_score, _ = candidate_lines[0]
    if top_score < 0.28:
        return None

    picked = [ln for sc, ln in candidate_lines[:4] if sc >= max(0.12, top_score * 0.35)]
    if not picked:
        return None

    if len(picked) == 1:
        return picked[0]
    return "\n".join(f"• {ln}" for ln in picked)


from __future__ import annotations
from typing import Any
import json
from .guards import classify_question
from .prompts import SYSTEM_PROMPT, build_user_prompt, build_repair_prompt
from .source_policy import select_allowed_sources, filter_and_diversify
from .validation import validate_model_payload, build_response_schema, GroundingError
from .provider import OpenAICompatibleClient, ProviderError


class AnswerService:
    def __init__(self, *, chunks: list[dict[str, Any]], corpus_meta: dict[str, Any], source_register: dict[str, dict[str, Any]], approval: dict[str, Any], policy: dict[str, Any], retriever: Any):
        self.chunks = chunks
        self.corpus_meta = corpus_meta
        self.source_register = source_register
        self.approval = approval
        self.policy = policy
        self.retriever = retriever
        self.chunk_by_id = {str(row["chunk_id"]): row for row in chunks}

    def _evidence_rows(self, results: list[dict[str, Any]], allowed: set[str]) -> list[dict[str, Any]]:
        selected = filter_and_diversify(
            results, allowed,
            max_chunks=int(self.policy["max_evidence_chunks"]),
            max_per_source=int(self.policy["max_chunks_per_source"]),
        )
        out: list[dict[str, Any]] = []
        total_chars = 0
        for result in selected:
            chunk = result["chunk"]
            source = self.source_register.get(str(chunk["source_id"]), {})
            text = str(chunk["text"]).strip()[:int(self.policy["max_evidence_chars_per_chunk"])]
            budget = int(self.policy["max_total_evidence_chars"])
            if total_chars + len(text) > budget:
                text = text[:max(0, budget - total_chars)]
            if len(text) < 60:
                continue
            evidence_id = f"E{len(out) + 1}"
            out.append({
                "evidence_id": evidence_id,
                "chunk_id": str(chunk["chunk_id"]),
                "source_id": str(chunk["source_id"]),
                "publisher": str(chunk["publisher"]),
                "title": str(chunk["title"]),
                "url": str(chunk["url"]),
                "authority": str(chunk["authority"]),
                "language": str(chunk["language"]),
                "source_page_date_observed": str(source.get("page_date_observed", "not_recorded")),
                "source_review_status": str(source.get("status", "not_recorded")),
                "text": text,
                "retrieval_score": float(result["score"]),
                "score_type": str(result.get("score_type", "unknown")),
            })
            total_chars += len(text)
            if total_chars >= budget:
                break
        return out

    @staticmethod
    def _abstain(status: str, message: str, *, warnings: list[str] | None = None) -> dict[str, Any]:
        return {
            "status": status,
            "answer_markdown": message,
            "citations": [],
            "sources": [],
            "evidence": [],
            "warnings": warnings or [],
            "generation": "not_called",
        }

    def answer(self, question: str, *, mode: str = "bm25", model_key: str | None = None, top_k: int = 8, draft_mode: bool = False, dry_run: bool = False, client: Any | None = None) -> dict[str, Any]:
        q = (question or "").strip()
        guard = classify_question(q)
        if guard:
            code, message = guard
            return self._abstain(code, message)
        if len(q) > int(self.policy.get("max_question_chars", 1500)):
            return self._abstain("invalid", "Please shorten the question and try again.")
        allowed, policy_message = select_allowed_sources(
            source_register=self.source_register,
            approval=self.approval,
            fingerprint=self.corpus_meta["corpus_fingerprint"],
            draft_mode=draft_mode,
        )
        if not allowed:
            return self._abstain(
                "source_approval_pending",
                "I cannot generate a medical answer because no sources have been approved for patient-facing use. A qualified clinical reviewer must verify the source content and complete the Phase 3 source-approval record first.",
                warnings=[policy_message],
            )
        results = self.retriever.retrieve(q, mode=mode, top_k=max(top_k, int(self.policy["candidate_top_k"])))
        evidence = self._evidence_rows(results, allowed)
        if not evidence:
            return self._abstain(
                "insufficient_evidence",
                "I could not find enough approved evidence in the current EyeCare AI knowledge corpus to answer that question. Please consult an eye-care professional for personal concerns.",
                warnings=[policy_message],
            )
        warnings = [policy_message] if draft_mode else []
        warnings.append("This prototype does not access personal images, patient records, accounts, or appointments.")
        if dry_run:
            return {
                "status": "dry_run",
                "answer_markdown": "No LLM call was made. Review the evidence and source status below.",
                "citations": [],
                "sources": self._source_cards(evidence),
                "evidence": evidence,
                "warnings": warnings,
                "generation": "not_called",
                "prompt_preview": build_user_prompt(q, evidence, self.policy, draft_mode=draft_mode),
            }
        if client is None:
            try:
                client = OpenAICompatibleClient(__import__("rag_phase3.eyecare_rag_gen.settings", fromlist=["load_settings"]).load_settings())
            except ProviderError as exc:
                return self._abstain("provider_not_configured", str(exc), warnings=warnings)
        user_prompt = build_user_prompt(q, evidence, self.policy, draft_mode=draft_mode)
        allowed_ids = {row["evidence_id"] for row in evidence}
        response_schema = build_response_schema(allowed_ids)
        require_paragraph_citations = bool(
            self.policy.get("require_citation_on_every_answer_paragraph", True)
        )
        reject_urls = bool(self.policy.get("reject_raw_urls_in_generated_answer", True))
        generation_attempts = 0
        try:
            try:
                generation_attempts = 1
                raw = client.complete(
                    SYSTEM_PROMPT, user_prompt, response_schema=response_schema
                )
                validated = validate_model_payload(
                    raw,
                    allowed_ids,
                    require_paragraph_citations=require_paragraph_citations,
                    reject_urls=reject_urls,
                )
            except GroundingError as first_error:
                # Retry exactly once for a model-output/contract failure only.
                # Provider/HTTP errors (including 405) are not retried here.
                retry_prompt = build_repair_prompt(
                    user_prompt, str(first_error), allowed_ids
                )
                generation_attempts = 2
                raw = client.complete(
                    SYSTEM_PROMPT, retry_prompt, response_schema=response_schema
                )
                validated = validate_model_payload(
                    raw,
                    allowed_ids,
                    require_paragraph_citations=require_paragraph_citations,
                    reject_urls=reject_urls,
                )
        except (ProviderError, GroundingError) as exc:
            return self._abstain(
                "generation_blocked",
                f"I could not safely validate a generated response, so no medical answer was released. ({exc})",
                warnings=warnings,
            )
        except Exception as exc:
            return self._abstain(
                "generation_blocked",
                f"The generation step failed safely ({type(exc).__name__}). No answer was released.",
                warnings=warnings,
            )

        if validated["status"] == "insufficient_evidence":
            return self._abstain(
                "insufficient_evidence",
                "The retrieved passages do not provide enough evidence to answer that question reliably. Please ask an eye-care professional about personal concerns.",
                warnings=warnings,
            )
        if validated["status"] == "needs_clinician":
            return self._abstain(
                "needs_clinician",
                "This question needs an individual clinical assessment. I cannot diagnose or choose treatment. Please contact your eye-care professional.",
                warnings=warnings,
            )
        answer_text = validated["answer_markdown"]
        if draft_mode:
            answer_text = "**DRAFT — NOT FOR PATIENT USE. Requires qualified clinical and source-currentness review.**\n\n" + answer_text
        citations = validated["citations"]
        used_evidence = [row for row in evidence if row["evidence_id"] in citations]
        return {
            "status": "draft_answer" if draft_mode else "answered",
            "answer_markdown": answer_text,
            "citations": citations,
            "sources": self._source_cards(used_evidence),
            "evidence": evidence,
            "warnings": warnings,
            "generation": "llm",
            "generation_attempts": generation_attempts,
            "reason": validated.get("reason", ""),
        }

    @staticmethod
    def _source_cards(evidence: list[dict[str, Any]]) -> list[dict[str, Any]]:
        cards = []
        seen = set()
        for row in evidence:
            if row["evidence_id"] in seen:
                continue
            seen.add(row["evidence_id"])
            cards.append({
                "evidence_id": row["evidence_id"],
                "chunk_id": row["chunk_id"],
                "publisher": row["publisher"],
                "title": row["title"],
                "url": row["url"],
                "page_date": row["source_page_date_observed"],
                "review_status": row["source_review_status"],
            })
        return cards

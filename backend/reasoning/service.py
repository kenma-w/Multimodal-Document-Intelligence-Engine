from threading import BoundedSemaphore
from time import perf_counter
import json
import logging
import re

from google import genai
from google.genai import types

from .citations import validate_citation, validate_operand
from .context import make_context
from .prompts import INSUFFICIENT, SYSTEM, VERIFY
from .provider import AnswerModel, ModelError
from backend.core.config import Settings
from backend.schemas import AnswerPlan, AnswerResponse, Verification
from backend.reasoning.calculations import EvidenceError, calculate, numbers
from backend.retrieval import InvalidQuery, terms


log = logging.getLogger(__name__)


class Reasoner:
    def __init__(self, settings: Settings, retriever):
        self.settings = settings
        self.retriever = retriever
        self.slots = BoundedSemaphore(settings.answer_concurrency)
        self.model = AnswerModel(settings)

    def ask(self, store, doc_id: str, question: str) -> AnswerResponse:
        if not self.settings.gemini_api_key.get_secret_value().strip():
            raise ModelError(503, "Configure GEMINI_API_KEY and restart the server.")
        if not self.slots.acquire(blocking=False):
            raise ModelError(429, "Question processing is busy. Try again shortly.")
        started = perf_counter()
        try:
            return self.answer(store, doc_id, question)
        except Exception as exc:
            log.error("answer_failed doc_id=%s model=%s latency_ms=%.2f error_type=%s",
                      doc_id, self.settings.gemini_model, (perf_counter() - started) * 1000, type(exc).__name__)
            raise
        finally:
            self.slots.release()

    def answer(self, store, doc_id: str, question: str) -> AnswerResponse:
        started = perf_counter()
        doc = store.get(doc_id)
        usage, warnings, timings = [], [], {}
        search_started = perf_counter()
        retrieved = self.retriever.search(store, doc_id, question)
        results = retrieved["results"]
        warnings.extend(retrieved["warnings"])
        timings["retrieval_ms"] = round((perf_counter() - search_started) * 1000, 2)

        def respond(status="insufficient", answer=INSUFFICIENT, evidence=None, calculation=None):
            evidence = evidence or []
            elapsed = round((perf_counter() - started) * 1000, 2)
            costs = [call["estimated_cost_usd"] for call in usage]
            cost = sum(costs) if all(value is not None for value in costs) else None
            log.info("answer_finished", extra={"fields": {"doc_id": doc_id, "status": status, "latency_ms": elapsed,
                "model": self.settings.gemini_model, "estimated_cost_usd": cost, "usage": usage, "timings": timings}})
            return AnswerResponse(answer=answer, source_pages=sorted({item["page"] for item in evidence}),
                evidence=evidence, evidence_status=status, latency_ms=elapsed, estimated_cost_usd=cost,
                model=self.settings.gemini_model, usage=usage, timings=timings,
                calculation=calculation, warnings=list(dict.fromkeys(warnings)))

        generic = {"value", "values", "amount", "number", "total", "much", "many", "please", "tell", "me", "give", "show", "you", "could"}
        if not set(terms(question)) - generic:
            return respond("ambiguous", "Which metric, entity or period would you like the value for?")
        if not results:
            return respond()
        with genai.Client(api_key=self.settings.gemini_api_key.get_secret_value(),
                http_options=types.HttpOptions(timeout=self.settings.gemini_timeout_seconds * 1000,
                    retry_options=types.HttpRetryOptions(attempts=1))) as client:
            feedback = ""
            for round_num in range(2):
                context, context_warnings = make_context(store, doc, results, self.settings, question)
                warnings.extend(context_warnings)
                if not context:
                    return respond()
                if re.search(r"\b(chart|graph|diagram|flowchart|legend|axis|axes|arrows?)\b|\bfigure\s+\d+", question, re.I) and not any(entry["image"] for entry in context.values()):
                    warnings.append("No relevant visual image was available to support this question.")
                    return respond()
                public = [entry["public"] for entry in context.values()]
                call_started = perf_counter()
                plan = self.model.generate(client, AnswerPlan, SYSTEM,
                    {"question": question, "document_pages": doc.page_count, "retrieval_is_partial": True,
                     "visual_status": doc.visual_status, "evidence": public, "validation_feedback": feedback}, context, usage)
                timings["reasoning_ms"] = timings.get("reasoning_ms", 0) + round((perf_counter() - call_started) * 1000, 2)
                if plan.status == "ambiguous":
                    return respond("ambiguous", plan.clarification.strip() or "Please clarify which entity, period or metric you mean.")
                if plan.status == "insufficient":
                    if round_num == 0 and plan.missing_queries:
                        extra = []
                        extra_started = perf_counter()
                        for query in plan.missing_queries[:2]:
                            if not query.strip() or len(query) > 500:
                                continue
                            try:
                                found = self.retriever.search(store, doc_id, query)
                            except InvalidQuery:
                                warnings.append("A generated retrieval query exceeded the embedding limit and was skipped.")
                                continue
                            extra.extend(found["results"])
                        timings["retrieval_ms"] += round((perf_counter() - extra_started) * 1000, 2)
                        results = extra + results
                        continue
                    return respond()
                try:
                    evidence, calculation = [], None
                    extrema = re.search(r"\b(highest|lowest|largest|smallest|maximum|minimum)\b", question, re.I)
                    if (plan.claims and not plan.calculation and extrema and any(len(entry["public"]["visual_values"]) > 1 for entry in context.values())):
                        raise EvidenceError("A numeric chart extremum requires a min/max calculation using the relevant stored data points.")
                    if plan.calculation:
                        operands = []
                        fingerprints = set()
                        for operand in plan.calculation.operands:
                            item, citation = validate_operand(operand, context, doc)
                            fingerprint = (operand.evidence_id, item["source_position"])
                            if fingerprint in fingerprints:
                                raise EvidenceError("The same source value was counted twice.")
                            fingerprints.add(fingerprint)
                            operands.append(item)
                            evidence.append(citation)
                        calculation = calculate(plan.calculation, operands)
                        calculation["operands"] = [operand.model_dump() for operand in plan.calculation.operands]
                        answer = calculation["answer"]
                    else:
                        if not plan.claims:
                            raise EvidenceError("A sufficient answer must include supported claims.")
                        for claim in plan.claims:
                            citations = [validate_citation(citation, context, doc) for citation in claim.citations]
                            supported_numbers = [value for citation in citations
                                for text in [citation["content"], *[cell["text"] for cell in citation["cells"]
                                    if cell.get("column_header") or cell.get("row_header")]]
                                for value in numbers(text)]
                            if any(value not in supported_numbers for value in numbers(claim.text)):
                                raise EvidenceError("A numeric claim is not present in its cited evidence; use a calculation for derived values.")
                            evidence.extend(citations)
                        answer = " ".join(claim.text.strip() for claim in plan.claims)
                    verify_started = perf_counter()
                    checked = self.model.generate(client, Verification, VERIFY,
                        {"question": question, "proposed_answer": answer, "calculation": calculation,
                         "evidence": public, "citations": evidence}, context, usage)
                    timings["verification_ms"] = round((perf_counter() - verify_started) * 1000, 2)
                    if not checked.supported:
                        warnings.append("The proposed answer did not pass the evidence support check.")
                        if checked.contradictory:
                            return respond("ambiguous", "The retrieved evidence is inconsistent. Please clarify the intended entity, period or metric.")
                        return respond()
                    unique = {}
                    for citation in evidence:
                        key = json.dumps(citation, sort_keys=True)
                        unique[key] = citation
                    return respond("sufficient", answer, list(unique.values()), calculation)
                except EvidenceError as exc:
                    feedback = str(exc)
                    if round_num == 1:
                        warnings.append("A generated answer could not be validated against the retrieved evidence.")
                        return respond()
            return respond()

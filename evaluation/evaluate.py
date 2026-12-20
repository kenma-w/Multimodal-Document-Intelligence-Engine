import argparse
import json
import math
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.config import Settings
from generate import generate


def contains(text, value):
    text, value = text.casefold(), value.casefold()
    if re.fullmatch(r"[\d,]+", value):
        return bool(re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text))
    return value in text


def groups_match(text, groups):
    return all(any(contains(text, value) for value in group) for group in groups)


def summary(results):
    executed = [row for row in results if row.get("execution_status") != "not_executed"]
    latencies = sorted(row["latency_ms"] for row in executed if row.get("latency_ms") is not None)
    categories = {}
    for category in sorted({row["category"] for row in results}):
        rows = [row for row in executed if row["category"] == category]
        categories[category] = {"count": len(rows), "passed": sum(row["passed"] for row in rows),
            "pass_rate": sum(row["passed"] for row in rows) / len(rows) if rows else None}
    costs = [row.get("estimated_cost_usd") for row in executed]
    insufficient = [row for row in executed if row["expected_status"] == "insufficient"]
    return {"total": len(results), "executed": len(executed), "passed": sum(row["passed"] for row in executed),
        "answer_accuracy": sum(row.get("answer_correct", False) for row in executed) / len(executed) if executed else None,
        "source_page_accuracy": sum(row.get("source_correct", False) for row in executed) / len(executed) if executed else None,
        "evidence_correctness": sum(row.get("evidence_correct", False) for row in executed) / len(executed) if executed else None,
        "abstention_accuracy": sum(row["passed"] for row in insufficient) / len(insufficient) if insufficient else None,
        "average_latency_ms": sum(latencies) / len(latencies) if latencies else None,
        "p95_latency_ms": latencies[max(0, math.ceil(len(latencies) * .95) - 1)] if latencies else None,
        "estimated_total_cost_usd": sum(costs) if costs and all(cost is not None for cost in costs) else None,
        "by_category": categories}


def check(question, actual, sources):
    expected_status = question["expected_status"]
    status_ok = actual["evidence_status"] == expected_status
    answer_ok = status_ok and groups_match(actual["answer"], question["answer_groups"])
    if "expected_number" in question:
        calc = actual.get("calculation")
        values = [float(calc["result"])] if calc else [float(value.replace(",", "")) for value in re.findall(r"[-+]?\d[\d,]*(?:\.\d+)?", actual["answer"])]
        answer_ok = answer_ok and any(math.isclose(value, question["expected_number"], abs_tol=.0001) for value in values)
    source_ok = sorted(actual["source_pages"]) == sorted(question["expected_pages"])
    evidence = actual["evidence"]
    provenance_ok = all(item["id"] in sources and item["page"] == sources[item["id"]]["page"] for item in evidence)
    text = json.dumps(evidence, ensure_ascii=False)
    evidence_ok = provenance_ok and groups_match(text, question["expected_evidence"])
    if expected_status == "sufficient":
        evidence_ok = evidence_ok and bool(evidence)
    else:
        evidence_ok = evidence_ok and not evidence
    return answer_ok, source_ok, evidence_ok


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--only-failed", action="store_true")
    parser.add_argument("--ids", nargs="*", type=int)
    parser.add_argument("--timeout", type=int, default=300)
    args = parser.parse_args()
    questions = json.loads((ROOT / "evaluation/questions.json").read_text())
    output = ROOT / "evaluation/results.json"
    previous = json.loads(output.read_text()) if output.exists() else {"results": []}
    old = {row["id"]: row for row in previous["results"]}
    results = dict(old) if args.only_failed or args.ids else {}
    settings = Settings()
    folder = generate(ROOT / "data/evaluation")
    docs, contents = {}, {}

    def save():
        rows = sorted(results.values(), key=lambda row: row["id"])
        output.write_text(json.dumps({"generated_at": datetime.now(timezone.utc).isoformat(),
            "model": settings.gemini_model, "comparison": "Expected answer terms/numbers, exact source-page sets, expected evidence terms and source-ID provenance; manual overrides are explicitly recorded.",
            "summary": summary(rows), "results": rows}, indent=2, ensure_ascii=False), encoding="utf-8")

    with httpx.Client(base_url=args.url, timeout=args.timeout) as client:
        for question in questions:
            qid, name = question["id"], question["document"]
            if args.ids and qid not in args.ids:
                continue
            if args.only_failed and old.get(qid, {}).get("passed"):
                continue
            row = {**question, "actual_answer": None, "actual_pages": [], "actual_evidence": [],
                "actual_status": None, "answer_correct": False, "source_correct": False,
                "evidence_correct": False, "passed": False, "latency_ms": None, "estimated_cost_usd": None}
            if not settings.gemini_api_key.get_secret_value().strip():
                row.update(execution_status="not_executed", error="GEMINI_API_KEY is not configured")
                results[qid] = row; save(); continue
            started = time.perf_counter()
            try:
                if name not in docs:
                    with (folder / name).open("rb") as stream:
                        response = client.post("/api/documents", files={"file": (name, stream, "application/pdf")})
                    response.raise_for_status()
                    doc = response.json()
                    deadline = time.monotonic() + 600
                    while time.monotonic() < deadline:
                        doc = client.get(f"/api/documents/{doc['doc_id']}").json()
                        if doc["status"] == "failed" or doc["index_status"] in ("ready", "failed"):
                            break
                        time.sleep(.5)
                    if doc["status"] != "ready" or doc["index_status"] != "ready":
                        raise RuntimeError(doc.get("error") or doc.get("index_error") or "Document processing did not complete")
                    docs[name] = doc
                    response = client.get(f"/api/documents/{doc['doc_id']}/content")
                    response.raise_for_status()
                    contents[name] = {item["id"]: item for item in response.json()}
                    print("DOCUMENT", name, doc["doc_id"], "visuals", doc["visual_status"], flush=True)
                doc = docs[name]
                response = client.post(f"/api/documents/{doc['doc_id']}/ask", json={"question": question["question"]})
                response.raise_for_status()
                actual = response.json()
                answer_ok, source_ok, evidence_ok = check(question, actual, contents[name])
                row.update(execution_status="executed", doc_id=doc["doc_id"], actual_answer=actual["answer"],
                    actual_pages=actual["source_pages"], actual_evidence=actual["evidence"], actual_status=actual["evidence_status"],
                    answer_correct=answer_ok, source_correct=source_ok, evidence_correct=evidence_ok,
                    passed=answer_ok and source_ok and evidence_ok, latency_ms=actual["latency_ms"],
                    estimated_cost_usd=actual["estimated_cost_usd"], model=actual["model"],
                    calculation=actual.get("calculation"), warnings=actual.get("warnings", []),
                    usage=actual.get("usage", []), timings=actual.get("timings", {}),
                    doc_timings=doc["timings"], visual_status=doc["visual_status"],
                    manual_review_required=not evidence_ok and any(e["type"] in ("chart", "diagram", "image") for e in actual["evidence"]))
            except Exception as exc:
                message = str(exc).replace(settings.gemini_api_key.get_secret_value(), "[REDACTED]")
                row.update(execution_status="error", error=message[:600], latency_ms=round((time.perf_counter() - started) * 1000, 2))
            if qid in old:
                row["previous_attempts"] = old[qid].get("previous_attempts", []) + [{key: old[qid].get(key) for key in ("actual_answer", "actual_status", "passed", "error", "latency_ms")}]
            results[qid] = row
            save()
            print("QUESTION", qid, "PASS" if row["passed"] else "FAIL", row.get("actual_status"), row.get("actual_answer") or row.get("error"), flush=True)
    print(json.dumps(summary(list(results.values())), indent=2))


if __name__ == "__main__":
    main()

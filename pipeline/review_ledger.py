"""Manual reapproval of existing comparison/price facts; never promotes collector values."""
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

from . import diff_update as du, snapshot as sn

LEDGER = Path(__file__).resolve().parents[1] / "config" / "review-approvals.json"
require = du.require
HASH = re.compile(r"[a-f0-9]{64}")
TARGET = re.compile(r"comparison/[A-Za-z0-9_.:-]+/(?:fact|price)/[A-Za-z0-9_.:-]+")


def targets(snapshot):
    result = {}
    for service in snapshot["comparison"]:
        prefix = "comparison/" + service["service_id"]
        for key, fact in service["facts"].items():
            result[prefix + "/fact/" + key] = (fact, {})
        for plan in service["plans"]:
            result[prefix + "/price/" + plan["plan_id"]] = (
                plan["amount"], {k: v for k, v in plan.items() if k != "amount"})
    return result


def fingerprint(target, fact, context):
    payload = {"target": target, "value": fact["value"],
               "source_ids": sorted(fact["source_ids"]),
               "conditions": fact["conditions"], "context": context}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                      separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def evidence(snapshot, fact):
    if not fact["source_ids"]:
        return None
    rows = {}
    for sid in sorted(fact["source_ids"]):
        row = snapshot["sources"][sid]
        if row["status"] != "ok" or not row["document_hash"]:
            return None
        rows[sid] = {k: row[k] for k in ("url", "document_hash", "checked_at")}
    return rows


def manifest(snapshot):
    proposals, blocked = [], Counter()
    for target, (fact, context) in sorted(targets(snapshot).items()):
        if fact["value"] is None:
            blocked["no_value"] += 1
            continue
        if fact["status"] == "verified":
            blocked["already_verified"] += 1
            continue
        if context and (not context["region"] or not context["currency"] or context["billing_cycle"] == "unknown"):
            blocked["missing_price_context"] += 1
            continue
        sources = evidence(snapshot, fact)
        if not sources:
            blocked["missing_current_hash_or_source"] += 1
            continue
        proposals.append({"value": fact["value"], "conditions": fact["conditions"],
                          "context": context, "status": fact["status"],
                          "previous_checked_at": fact["checked_at"],
                          "approval": {"target": target, "fingerprint": fingerprint(target, fact, context),
                                       "snapshot_generated_at": snapshot["generated_at"],
                                       "sources": sources, "reviewed_at": None, "approved": False}})
    return {"schema_version": 1, "snapshot_generated_at": snapshot["generated_at"],
            "eligible": len(proposals), "blocked": dict(blocked), "proposals": proposals}


def validate_ledger(data):
    require(isinstance(data, dict) and set(data) == {"schema_version", "approvals"} and
            type(data["schema_version"]) is int and data["schema_version"] == 1 and
            isinstance(data["approvals"], list) and len(data["approvals"]) <= 250, "approval ledger schema")
    seen = set()
    for entry in data["approvals"]:
        require(isinstance(entry, dict) and set(entry) == {"target", "fingerprint", "sources", "reviewed_at", "approved", "snapshot_generated_at"},
                "approval entry schema")
        t = entry["target"]
        require(isinstance(t, str) and len(t) <= 260 and TARGET.fullmatch(t) and t not in seen, "approval target")
        seen.add(t)
        require(entry["approved"] is True and isinstance(entry["fingerprint"], str) and
                HASH.fullmatch(entry["fingerprint"]), "explicit approval and fingerprint required")
        reviewed = sn.ts(entry["reviewed_at"])
        require(sn.ts(entry["snapshot_generated_at"]) <= reviewed, "review before snapshot")
        sources = entry["sources"]
        require(isinstance(sources, dict) and 0 < len(sources) <= 20, "approval source evidence")
        for sid, row in sources.items():
            sn.shape(sid, sn.ID)
            require(isinstance(row, dict) and set(row) == {"url", "document_hash", "checked_at"} and
                    isinstance(row["url"], str) and isinstance(row["document_hash"], str) and
                    HASH.fullmatch(row["document_hash"]), "approval source shape")
            sn.safe_url(row["url"])
            require(sn.ts(row["checked_at"]) <= reviewed, "review before evidence collection")
    return data["approvals"]


def load(path=LEDGER):
    return validate_ledger(du.read_json(Path(path), 500_000))


def apply(previous, updated, approvals):
    """Only the status and confirmation time may change; each review is single-use."""
    old_targets, new_targets = targets(previous), targets(updated)
    report = Counter()
    for entry in approvals:
        target, reviewed = entry["target"], sn.ts(entry["reviewed_at"])
        if entry["snapshot_generated_at"] != previous["generated_at"]:
            report["snapshot_mismatch"] += 1
            continue
        if target not in old_targets or target not in new_targets:
            report["unknown_target"] += 1
            continue
        old, old_context = old_targets[target]
        fact, context = new_targets[target]
        if (old["value"] is None or fact["value"] is None or
            fingerprint(target, old, old_context) != entry["fingerprint"] or
            fingerprint(target, fact, context) != entry["fingerprint"]):
            report["fact_mismatch"] += 1
            continue
        if old["checked_at"] and reviewed <= sn.ts(old["checked_at"]):
            report["already_used_or_older"] += 1
            continue
        if reviewed > sn.ts(updated["generated_at"]):
            report["future_review"] += 1
            continue
        if context and (not context["region"] or not context["currency"] or context["billing_cycle"] == "unknown"):
            report["missing_price_context"] += 1
            continue
        current = evidence(updated, fact)
        expected = entry["sources"]
        # Require both the reviewed public observation and current collection.
        # The generation binding above prevents replay even after a hash reversion.
        prior = evidence(previous, old)
        if (not current or not prior or set(current) != set(expected) or set(prior) != set(expected)
            or any(current[i]["url"] != e["url"] or current[i]["document_hash"] != e["document_hash"]
                   or prior[i]["url"] != e["url"] or prior[i]["document_hash"] != e["document_hash"]
                   or sn.ts(prior[i]["checked_at"]) < sn.ts(e["checked_at"])
                   or sn.ts(current[i]["checked_at"]) < reviewed
                   for i, e in expected.items())):
            report["source_mismatch"] += 1
            continue
        fact["status"] = "verified"
        fact["checked_at"] = entry["reviewed_at"]
        report["applied"] += 1
    return dict(report)


def main():
    if len(sys.argv) != 4 or sys.argv[1] != "manifest":
        raise SystemExit("usage: manifest PREVIOUS OUTPUT")
    from . import refresh_snapshot as refresh
    snapshot = refresh.existing(Path(sys.argv[2]).read_bytes())
    result = manifest(snapshot)
    with Path(sys.argv[3]).open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    print("QUALITY_REVIEW " + json.dumps({k: v for k, v in result.items() if k != "proposals"}, sort_keys=True))
    # Only information already present in the validated public snapshot.
    print("REVIEW_MANIFEST_BEGIN")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("REVIEW_MANIFEST_END")
    print("QUALITY_REVIEW_PASS")


if __name__ == "__main__":
    main()

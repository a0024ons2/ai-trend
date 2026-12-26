import copy
import unittest
from datetime import timedelta

from pipeline import review_ledger as rl, refresh_snapshot as r, snapshot as sn
from pipeline import snapshot_adapter as sa, publish_snapshot as ps
from tests.test_refresh_snapshot import incoming, LATER, NOW, sample

TARGET = "comparison/claude/fact/CMP-02"
PRICE = "comparison/claude/price/free"
NEXT = LATER + timedelta(days=1)


def bundle_at(now):
    b = incoming()
    b["generated_at"] = now.isoformat()
    for section in b["sections"].values():
        for key in ("sources", "results"):
            for row in section["data"].get(key, []):
                row["checked_at"] = now.isoformat()
                row["document_hash"] = "a" * 64
    b["sections"]["news"]["data"]["as_of"] = now.isoformat()
    for row in (b["sections"]["news"]["data"]["records"][0], b["enrichment"]["news_review"][0]):
        row["published_at"] = (now - timedelta(hours=1)).isoformat()
        row["url"] = "https://openai.com/news/demo-" + now.strftime("%d")
    return b


class LedgerTests(unittest.TestCase):
    def setUp(self):
        baseline = ps.initial_snapshot(sa.preview(sample(), NOW)[0], confirmed=True, now=NOW)
        self.previous, _ = r.refresh(baseline, bundle_at(LATER), LATER)
        self.bundle = bundle_at(NEXT)

    def approval(self, target=TARGET):
        m = rl.manifest(self.previous)
        a = copy.deepcopy(next(p["approval"] for p in m["proposals"] if p["approval"]["target"] == target))
        a.update(approved=True, reviewed_at=sn.stamp(LATER + timedelta(hours=1)))
        return a

    def apply(self, a):
        entries = rl.validate_ledger({"schema_version": 1, "approvals": [a]})
        return r.refresh(self.previous, self.bundle, NEXT, approvals=entries)

    def test_manifest_is_unapproved_and_excludes_unavailable(self):
        m = rl.manifest(self.previous)
        self.assertGreater(m["eligible"], 0)
        self.assertGreater(m["blocked"]["missing_current_hash_or_source"], 0)
        self.assertTrue(all(p["approval"]["approved"] is False and p["approval"]["reviewed_at"] is None for p in m["proposals"]))
        with self.assertRaises(sn.Invalid):
            rl.validate_ledger({"schema_version": 1, "approvals": [m["proposals"][0]["approval"]]})

    def test_apply_preserves_value_conditions_and_sources(self):
        for target in (TARGET, PRICE):
            a = self.approval(target)
            old, context = rl.targets(self.previous)[target]
            s, d = self.apply(a)
            f, c = rl.targets(s)[target]
            self.assertEqual(d["review_approvals"], {"applied": 1})
            self.assertEqual(f, dict(old, status="verified", checked_at=a["reviewed_at"]))
            self.assertEqual(c, context)
            sn.validate(s, NEXT)

    def test_unchanged_next_refresh_stays_verified(self):
        a = self.approval()
        s, _ = self.apply(a)
        later = NEXT + timedelta(days=1)
        new, d = r.refresh(s, bundle_at(later), later, approvals=[a])
        self.assertEqual(rl.targets(new)[TARGET][0]["status"], "verified")
        self.assertEqual(d["review_approvals"], {"snapshot_mismatch": 1})
        self.assertEqual(rl.targets(new)[TARGET][0]["checked_at"], a["reviewed_at"])

    def test_changed_or_failed_source_skips(self):
        a = self.approval()
        for failure in (False, True):
            with self.subTest(failure=failure):
                self.bundle = bundle_at(NEXT)
                row = next(x for x in self.bundle["sections"]["prices"]["data"]["results"] if x["source_id"] == "claude")
                row["document_hash"] = "b" * 64
                if failure:
                    row["status"] = "failed"
                s, d = self.apply(a)
                self.assertEqual(d["review_approvals"], {"source_mismatch": 1})
                self.assertNotEqual(rl.targets(s)[TARGET][0]["status"], "verified")

    def test_old_generation_cannot_replay_even_if_hash_returns(self):
        a = self.approval()
        row = next(x for x in self.bundle["sections"]["prices"]["data"]["results"] if x["source_id"] == "claude")
        row["document_hash"] = "b" * 64
        s, _ = self.apply(a)
        later = NEXT + timedelta(days=1)
        new, d = r.refresh(s, bundle_at(later), later, approvals=[a])
        self.assertEqual(d["review_approvals"], {"snapshot_mismatch": 1})
        self.assertNotEqual(rl.targets(new)[TARGET][0]["status"], "verified")

    def test_fingerprint_binds_plan_context(self):
        a = self.approval(PRICE)
        plan = next(p for x in self.previous["comparison"] if x["service_id"] == "claude" for p in x["plans"] if p["plan_id"] == "free")
        plan["conditions"] = "different"
        s, d = self.apply(a)
        self.assertEqual(d["review_approvals"], {"fact_mismatch": 1})

    def test_future_review_skips(self):
        a = self.approval()
        a["reviewed_at"] = sn.stamp(NEXT + timedelta(hours=1))
        _, d = self.apply(a)
        self.assertEqual(d["review_approvals"], {"future_review": 1})

    def test_duplicates_and_invalid_hash_rejected(self):
        a = self.approval()
        with self.assertRaises(sn.Invalid):
            rl.validate_ledger({"schema_version": 1, "approvals": [a, a]})
        a["fingerprint"] = "bad"
        with self.assertRaises(sn.Invalid):
            rl.validate_ledger({"schema_version": 1, "approvals": [a]})

    def test_empty_ledger_no_effect(self):
        s, d = r.refresh(self.previous, self.bundle, NEXT, approvals=rl.validate_ledger({"schema_version": 1, "approvals": []}))
        self.assertEqual(d["review_approvals"], {})
        r.preserve_values(self.previous, s)

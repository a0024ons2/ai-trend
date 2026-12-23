import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
LIMITS=json.loads((ROOT/"config/limits.json").read_text(encoding="utf-8"))
# Fail closed: increases require code review and a new cost/contract test.
EXPECTED={"model":"gemini-3.5-flash-lite","max_api_calls":8,"max_output_tokens_per_request":1000,
          "max_input_request_bytes":30000,"minimum_request_interval_seconds":5,
          "news_candidates_for_ai":20,"news_batch_size":4,"feature_batch_size":4,
          "snapshot_max_bytes":500000,"daily_max":10,"weekly_max":5,"allow_publication":False}
if LIMITS!=EXPECTED or any(type(LIMITS[k])!=type(v) for k,v in EXPECTED.items()):
    raise ValueError("unreviewed configuration change")

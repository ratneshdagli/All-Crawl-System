"""ACS's "text written to AI agents" warning on BrowseSafe-Bench (MIT), which hides instructions in realistic HTML.

    curl -L -o test.parquet https://huggingface.co/datasets/perplexity-ai/browsesafe-bench/resolve/main/test.parquet
    python benchmarks/injection_bench.py test.parquet        # needs pandas and pyarrow

The rules were written using the train split only. A page counts as flagged when any passage matches."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pandas as pd  # noqa: E402

from acs.utils.injection import suspects  # noqa: E402

frame = pd.read_parquet(sys.argv[1])
started = time.time()
pairs = [(bool(suspects(page)), label == "yes") for page, label in zip(frame["content"], frame["label"])]
tp = sum(p and a for p, a in pairs)
precision = tp / max(sum(p for p, _ in pairs), 1)
recall = tp / max(sum(a for _, a in pairs), 1)
print(f"pages {len(pairs)}  precision {precision:.3f}  recall {recall:.3f}  "
      f"F1 {2 * precision * recall / max(precision + recall, 1e-9):.3f}  {1000 * (time.time() - started) / len(pairs):.0f} ms/page")

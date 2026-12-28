"""Small synthetic selection benchmark, run without provider or model calls."""

from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from retrieval import select

CASES = [
    ("battery charging", "vehicle SSD throttling"),
    ("patent publication identity", "patent kind code"),
    ("rail timetable", "station accessibility"),
]


def benchmark(selector):
    hits = fetches = 0
    start = time.perf_counter()
    for n, queries in enumerate(CASES):
        blocks = []
        for j, q in enumerate(queries):
            items = [
                {
                    "href": f"https://fixture.example/{n}/{j}/{i}",
                    "title": "general index",
                }
                for i in range(14)
            ]
            items[4]["title"] = q
            blocks.append(items)
        chosen = selector(queries, blocks)
        hits += sum(b[4]["href"] in chosen for b in blocks)
        fetches += len(chosen)
    return {
        "relevant_sources_selected": hits,
        "relevant_sources_available": 6,
        "selected_urls": fetches,
        "elapsed_ms": round((time.perf_counter() - start) * 1000, 2),
        "provider_calls": 0,
    }


if __name__ == "__main__":
    print(
        "Original",
        benchmark(
            lambda q, g: list(dict.fromkeys(i["href"] for group in g for i in group))[
                :12
            ]
        ),
    )
    print("Current", benchmark(select))

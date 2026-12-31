"""Reads the services' logs and shows the numbers CloudWatch shows on AWS.

docker compose logs --no-log-prefix | uv run scripts/metrics.py
kubectl logs --selector 'app in (gateway,catalog,ordering)' --tail -1 | uv run scripts/metrics.py
"""

import json
import sys
from collections import defaultdict
from collections.abc import Iterable
from typing import Any


def parse(lines: Iterable[str]) -> Iterable[dict[str, Any]]:
    for line in lines:
        # Kafka and PostgreSQL write plain text into the same stream.
        if line.startswith("{"):
            yield json.loads(line)


def main() -> None:
    durations: dict[str, list[float]] = defaultdict(list)
    failed: dict[str, int] = defaultdict(int)
    outbox_age: dict[str, float] = {}
    dead_letters = 0
    for entry in parse(sys.stdin):
        service = entry.get("service", "?")
        if "duration_ms" in entry:
            durations[service].append(entry["duration_ms"])
            failed[service] += entry["status"] >= 500
        if "outbox_age_seconds" in entry:
            outbox_age[service] = max(outbox_age.get(service, 0), entry["outbox_age_seconds"])
        dead_letters += entry.get("dead_letters", 0)

    print(f"{'service':<14}{'requests':>9}{'failed':>8}{'p50 ms':>9}{'p95 ms':>9}")
    for service, times in sorted(durations.items()):
        times.sort()
        middle, slow = times[len(times) // 2], times[int(len(times) * 0.95)]
        print(f"{service:<14}{len(times):>9}{failed[service]:>8}{middle:>9}{slow:>9}")
    print("\nOldest message that waited in an outbox, in seconds")
    for service, age in sorted(outbox_age.items()):
        print(f"{service:<14}{age:>9}")
    print(f"\nDead letters: {dead_letters}")


if __name__ == "__main__":
    main()

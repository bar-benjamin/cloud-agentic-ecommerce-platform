"""The sales report has to say the same as the orders themselves."""

import json
from uuid import uuid4

from conftest import Client, compose, eventually, run_sql

SOLD_ACCORDING_TO_THE_ORDERS = """
    SELECT json_build_object(
        'day', (o.created_at AT TIME ZONE 'UTC')::date,
        'category', l.category,
        'orders', count(DISTINCT o.id),
        'units', sum(l.quantity),
        'revenue_cents', sum(l.quantity * l.unit_price_cents)
    )
    FROM orders o JOIN order_lines l ON l.order_id = o.id
    WHERE o.status = 'PAID' AND l.category = '{category}'
    GROUP BY (o.created_at AT TIME ZONE 'UTC')::date, l.category
"""


def rows(output: str) -> list[dict[str, object]]:
    return [json.loads(line) for line in output.splitlines() if line.startswith("{")]


async def test_the_report_matches_the_orders(shopper: Client, new_product) -> None:
    category = f"test-{uuid4().hex[:8]}"
    product = await new_product(stock=10, category=category)
    orders = []
    for quantity in (1, 2, 3):
        await shopper.put_in_cart(product, quantity)
        order = await shopper.check_out()
        orders.append(await shopper.wait_for_status(order, "PAID"))
    await shopper.ok("POST", f"/orders/{orders[0]['id']}/cancel")
    await shopper.wait_for_status(orders[0], "CANCELLED")

    async def archived() -> list[str]:
        found = compose("exec", "-T", "archive", "sh", "-c", "cat /data/order-events/*/*.json")
        return [line for line in found.splitlines() if any(o["id"] in line for o in orders)]

    events = await eventually(archived, lambda lines: len(lines) == 4)
    # The same event again under another name, as if Kafka had delivered it twice.
    paid = next(line for line in events if orders[1]["id"] in line)
    folder = f"/data/order-events/day={orders[1]['created_at'][:10]}"
    compose("exec", "-T", "archive", "sh", "-c", f"echo '{paid}' > {folder}/{orders[1]['id']}.json")

    compose("run", "--rm", "report")
    report = rows(compose("run", "--rm", "report", "/reports/show.py", "/data/sales"))
    sold = rows(run_sql("ordering", SOLD_ACCORDING_TO_THE_ORDERS.format(category=category)))
    assert [row for row in report if row["category"] == category] == sold
    assert sold[0]["units"] == 5  # two orders, without the cancelled one

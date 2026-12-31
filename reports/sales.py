"""Turns the archived order events into one table: sales by day and category.

    spark-submit sales.py <events> <report>

Both are folders or s3a:// addresses. The report is Parquet with one folder per day.
"""

import sys

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as f

EVENTS = """
    type STRING, order_id STRING, ordered_at TIMESTAMP,
    lines ARRAY<STRUCT<category: STRING, quantity: INT, unit_price_cents: BIGINT>>
"""


def sales_by_day_and_category(events: DataFrame) -> DataFrame:
    # Kafka can deliver an event twice, and then it can be in the archive twice.
    paid = events.where(f.col("type") == "order.paid").dropDuplicates(["order_id"])
    cancelled = events.where(f.col("type") == "order.cancelled").select("order_id")
    kept = paid.join(cancelled, "order_id", "left_anti")
    lines = kept.select(
        "order_id", f.to_date("ordered_at").alias("day"), f.explode("lines").alias("line")
    )
    return lines.groupBy("day", "line.category").agg(
        f.countDistinct("order_id").alias("orders"),
        f.sum("line.quantity").alias("units"),
        f.sum(f.col("line.quantity") * f.col("line.unit_price_cents")).alias("revenue_cents"),
    )


def main(events_path: str, report_path: str) -> None:
    spark = (
        SparkSession.builder.appName("sales")
        # A day ends at midnight UTC, wherever this runs.
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    events = spark.read.schema(EVENTS).json(events_path)
    report = sales_by_day_and_category(events)
    # One small file per day is quicker to read than many tiny ones.
    report.repartition("day").write.mode("overwrite").partitionBy("day").parquet(report_path)
    spark.stop()


if __name__ == "__main__":
    main(*sys.argv[1:])

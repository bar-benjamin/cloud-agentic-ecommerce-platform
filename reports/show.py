"""Prints the sales report as one JSON object per line.

spark-submit show.py <report>
"""

import sys

from pyspark.sql import SparkSession

if __name__ == "__main__":
    spark = SparkSession.builder.appName("show-sales").getOrCreate()
    report = spark.read.parquet(sys.argv[1]).orderBy("day", "category")
    for row in report.selectExpr("to_json(struct(*)) AS line").collect():
        print(row.line)
    spark.stop()

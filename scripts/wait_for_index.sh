#!/bin/sh
# Waits until the search index has every demo product and review.
set -eu
cd "$(dirname "$0")/.."

for _ in $(seq 120); do
  waiting=$(docker compose exec -T kafka /opt/kafka/bin/kafka-consumer-groups.sh \
    --bootstrap-server localhost:9092 --describe --all-groups 2> /dev/null |
    awk '$1 ~ /^toolbox/ && $6 ~ /^[0-9]+$/ { sum += $6 } END { print sum + 0 }')
  [ "$waiting" -eq 0 ] && exit 0
  echo "$waiting messages left"
  sleep 5
done
exit 1

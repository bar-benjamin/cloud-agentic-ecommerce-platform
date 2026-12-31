#!/bin/sh
# Builds every image: build.sh <prefix> <release> [reports target]
#   build.sh ecommerce v1
set -eu
cd "$(dirname "$0")/.."
prefix=$1 release=$2 reports=${3:-local}

for service in gateway identity catalog ordering payments notifications toolbox assistant archive; do
  docker build --quiet --build-arg SERVICE=$service --tag "$prefix/$service:$release" .
done
docker build --quiet --file deploy/migrations/Dockerfile --tag "$prefix/migrations:$release" .
docker build --quiet --file reports/Dockerfile --target "$reports" --tag "$prefix/reports:$release" .

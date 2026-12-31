#!/bin/sh
# Builds the images, pushes them to ECR and rolls them out: release.sh <release>
# To go back, give it an older release. Then nothing is built again.
set -eu
cd "$(dirname "$0")"
release=$1
. ./common.sh

account=$(aws sts get-caller-identity --query Account --output text)
registry=$account.dkr.ecr.$AWS_REGION.amazonaws.com
export REGISTRY="$registry" ARCHIVE="ecommerce-archive-$account-$AWS_REGION"

aws ecr get-login-password | docker login --username AWS --password-stdin "$registry"
if ! docker manifest inspect "$registry/ecommerce/reports:$release" > /dev/null 2>&1; then
  ../build.sh "$registry/ecommerce" "$release" aws
  for image in $(cat ../images.txt); do
    docker push --quiet "$registry/ecommerce/$image:$release"
  done
fi
../k8s/release.sh aws "$release"

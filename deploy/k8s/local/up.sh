#!/bin/sh
# Creates a local cluster and releases the current code to it: up.sh [release]
set -eu
cd "$(dirname "$0")/../../.."
release=${1:-$(date +%Y%m%d-%H%M%S)}

kind get clusters 2> /dev/null | grep -qx ecommerce ||
  kind create cluster --name ecommerce --config deploy/k8s/local/cluster.yaml --wait 120s
kubectl config use-context kind-ecommerce

deploy/build.sh ecommerce "$release"
for image in $(cat deploy/images.txt); do
  kind load docker-image --name ecommerce "ecommerce/$image:$release"
done

set -a && . ./.env && set +a
deploy/k8s/secrets.sh postgres disable .secrets/jwt_private_key.pem
deploy/k8s/release.sh local "$release"
echo "Release $release runs at http://localhost:8080"

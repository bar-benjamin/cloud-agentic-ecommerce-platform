#!/bin/sh
# Rolls a release out and waits until it works: release.sh <local|aws> <release>
# If it doesn't work, it goes back to the release before.
set -eu
cd "$(dirname "$0")"
overlay=$1 release=$2

deployments="gateway identity catalog ordering payments notifications toolbox assistant archive"

render() {
  # The setup scripts are outside this folder, and Kustomize wants to be told that this is fine.
  kubectl kustomize --load-restrictor LoadRestrictionsNone "$overlay" |
    sed "s|REGISTRY/|${REGISTRY:-}/|; s|:RELEASE|:$release|; s|//ARCHIVE/|//${ARCHIVE:-}/|"
}

report=$(kubectl get cronjob sales-report --ignore-not-found --output "jsonpath={..image}")
render | kubectl apply -f -

for name in $deployments; do
  if ! kubectl rollout status "deployment/$name" --timeout 300s; then
    echo "$name did not become ready, going back"
    for each in $deployments; do kubectl rollout undo "deployment/$each" || true; done
    kubectl set image cronjob/sales-report "report=$report" || true
    exit 1
  fi
done

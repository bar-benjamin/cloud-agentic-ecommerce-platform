#!/bin/sh
# Adds processor measurements to the local cluster, so the autoscalers have something to read.
# On AWS it comes with the cluster.
set -eu
version=v0.8.0

kubectl apply -f "https://github.com/kubernetes-sigs/metrics-server/releases/download/$version/components.yaml"
# The machines of a local cluster have certificates that nobody signed.
kubectl patch deployment metrics-server --namespace kube-system --type json --patch \
  '[{"op": "add", "path": "/spec/template/spec/containers/0/args/-", "value": "--kubelet-insecure-tls"}]'
kubectl rollout status deployment/metrics-server --namespace kube-system --timeout 180s

#!/bin/sh
# Removes everything up.sh created, the data included.
set -eu
cd "$(dirname "$0")"
. ./common.sh

echo "This deletes the cluster, the database and every archived order in $AWS_REGION."
printf 'Type "delete" to go on: '
read -r answer
[ "$answer" = delete ] || exit 1

# Kubernetes made the load balancer and the disks, so Kubernetes has to remove them. Otherwise
# they stay, cost money, and keep the network from being deleted.
aws eks update-kubeconfig --name ecommerce
kubectl delete service gateway --ignore-not-found
kubectl delete statefulset kafka --ignore-not-found
kubectl delete persistentvolumeclaim --all

# CloudFormation can't delete a bucket that isn't empty.
aws s3 rm --recursive --only-show-errors "s3://$(output data Archive)"

for name in github monitoring permissions data cluster network; do
  echo "Deleting $name"
  aws cloudformation delete-stack --stack-name "ecommerce-$name"
  aws cloudformation wait stack-delete-complete --stack-name "ecommerce-$name"
done
echo "Everything is gone. Check it with: aws cloudformation list-stacks --stack-status-filter DELETE_FAILED"

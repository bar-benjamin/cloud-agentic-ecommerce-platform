#!/bin/sh
# Creates everything on AWS and releases the current commit: up.sh <email for warnings>
# This costs money from the first minute. down.sh removes all of it.
set -eu
cd "$(dirname "$0")"
email=$1
. ./common.sh

echo "This creates a cluster, a database and more in $AWS_REGION, and AWS bills you for it."
printf 'Type "yes" to go on: '
read -r answer
[ "$answer" = yes ] || exit 1

deploy network
deploy cluster
deploy data
deploy permissions
deploy monitoring Email="$email"

aws eks update-kubeconfig --name ecommerce
kubectl apply -f ../k8s/aws/storage-class.yaml

# The passwords go from Secrets Manager to the cluster. They are never written to a file.
read_secret() {
  aws secretsmanager get-secret-value --secret-id "$1" --query SecretString --output text
}
POSTGRES_PASSWORD=$(read_secret "$(output data DatabasePassword)" | jq -r .password)
SERVICE_DB_PASSWORD=$(read_secret ecommerce/service-db-password)
FIRST_ADMIN_PASSWORD=$(read_secret ecommerce/first-admin-password)
FIRST_ADMIN_EMAIL=$email
export POSTGRES_PASSWORD SERVICE_DB_PASSWORD FIRST_ADMIN_PASSWORD FIRST_ADMIN_EMAIL
database=$(output data DatabaseHost)
../../scripts/setup.sh
../k8s/secrets.sh "$database" require ../../.secrets/jwt_private_key.pem

kubectl create configmap create-databases --from-file=../postgres/create-databases.sh \
  --dry-run=client --output yaml | kubectl apply -f -
kubectl delete job create-databases --ignore-not-found
sed "s/DATABASE_HOST/$database/" databases.yaml | kubectl apply -f -
kubectl wait --for=condition=complete job/create-databases --timeout 180s

./release.sh "$(git rev-parse --short HEAD)"
kubectl get service gateway

#!/bin/sh
# Shared by the scripts in this folder.
AWS_REGION=${AWS_REGION:-$(aws configure get region || echo us-east-1)}
export AWS_REGION

# deploy <stack> [Parameter=value ...]
deploy() {
  name=$1 && shift
  echo "Creating or updating $name"
  aws cloudformation deploy --stack-name "ecommerce-$name" --template-file "stacks/$name.yaml" \
    --capabilities CAPABILITY_IAM CAPABILITY_NAMED_IAM CAPABILITY_AUTO_EXPAND \
    --no-fail-on-empty-changeset ${1:+--parameter-overrides "$@"}
}

# output <stack> <name>
output() {
  aws cloudformation describe-stacks --stack-name "ecommerce-$1" \
    --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text
}

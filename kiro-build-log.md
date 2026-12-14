# cafe-sl-kiro Serverless Build Log

Architecture: Customer → API Gateway (HTTP API) → Lambda (Event Function) → DynamoDB
Region: us-east-1. Account: masked `********3132` (last 4 = 3132). Build date: 2026-12-14.
All resources created are prefixed `cafe-sl-kiro`. No existing `cafe-sl-*` (console-built) resource was modified.

Tool used: AWS CLI v2 (`aws-cli/2.37.7 Python/3.14.6 Darwin/25.6.0 exe/arm64`).

---

## Step 1 - Environment

```
$ aws --version
aws-cli/2.37.7 Python/3.14.6 Darwin/25.6.0 exe/arm64

$ kiro --version
zsh: command not found: kiro   # Kiro CLI not on PATH in this shell; running as Kiro CLI ACP session.
# Kiro client: Kiro CLI (ACP). Model: Auto (server-selected dynamically).

$ aws sts get-caller-identity --region us-east-1   # account masked
{
  "UserId": "AIDA4QCG6DQWMLFQFPDX3",
  "Account": "********3132",
  "Arn": "arn:aws:iam::********3132:user/Admin_Secondary"
}

Region: us-east-1
```

---

## Step 2 - DynamoDB tables (PAY_PER_REQUEST)

```
$ aws dynamodb create-table --table-name cafe-sl-kiro-products \
    --attribute-definitions AttributeName=product_id,AttributeType=N \
    --key-schema AttributeName=product_id,KeyType=HASH \
    --billing-mode PAY_PER_REQUEST --region us-east-1
TableStatus: CREATING
TableArn: arn:aws:dynamodb:us-east-1:...:table/cafe-sl-kiro-products
TableId: c887f2c7-2340-47ac-8dbb-9e64faceb294

$ aws dynamodb create-table --table-name cafe-sl-kiro-orders \
    --attribute-definitions AttributeName=order_id,AttributeType=S \
    --key-schema AttributeName=order_id,KeyType=HASH \
    --billing-mode PAY_PER_REQUEST --region us-east-1
TableStatus: CREATING
TableArn: arn:aws:dynamodb:us-east-1:...:table/cafe-sl-kiro-orders
TableId: 8eecc363-c8bb-45f2-850c-5ad9d28a267f

$ aws dynamodb wait table-exists --table-name cafe-sl-kiro-products --region us-east-1
$ aws dynamodb wait table-exists --table-name cafe-sl-kiro-orders   --region us-east-1
$ aws dynamodb describe-table ... --query 'Table.TableStatus'
cafe-sl-kiro-products: ACTIVE
cafe-sl-kiro-orders:   ACTIVE
```

---

## Step 3 - Load menu

```
# Create products-kiro.json: rename top-level key "cafe-sl-products" -> "cafe-sl-kiro-products"
$ python3 (json load/rename/dump)
items: 9
top-level keys: ['cafe-sl-kiro-products']

$ aws dynamodb batch-write-item --request-items file://products-kiro.json --region us-east-1
{ "UnprocessedItems": {} }        # empty -> all written

$ aws dynamodb scan --table-name cafe-sl-kiro-products --select COUNT --region us-east-1
{ "Count": 9, "ScannedCount": 9 }  # == 9 OK
```

---

## Step 4 - IAM role cafe-sl-kiro-lambda-role

trust-policy-kiro.json: Principal Service lambda.amazonaws.com, Action sts:AssumeRole.
cafe-sl-kiro-dynamodb-access.json: Allow GetItem/PutItem/Scan/Query on the two cafe-sl-kiro table ARNs
(real account id used in ARNs).

```
$ aws iam create-role --role-name cafe-sl-kiro-lambda-role \
    --assume-role-policy-document file://trust-policy-kiro.json
Arn: arn:aws:iam::...:role/cafe-sl-kiro-lambda-role

$ aws iam attach-role-policy --role-name cafe-sl-kiro-lambda-role \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
attached

$ aws iam put-role-policy --role-name cafe-sl-kiro-lambda-role \
    --policy-name cafe-sl-kiro-dynamodb-access \
    --policy-document file://cafe-sl-kiro-dynamodb-access.json
put inline

$ sleep 15   # IAM propagation
```

---

## Step 5 - Lambda cafe-sl-kiro-app

```
$ aws lambda create-function --function-name cafe-sl-kiro-app \
    --runtime python3.13 --architectures arm64 \
    --handler lambda_function.lambda_handler \
    --memory-size 256 --timeout 10 \
    --role arn:aws:iam::...:role/cafe-sl-kiro-lambda-role \
    --zip-file fileb://cafe-sl-app.zip \
    --environment "Variables={PRODUCTS_TABLE=cafe-sl-kiro-products,ORDERS_TABLE=cafe-sl-kiro-orders,CURRENCY=$,TIME_ZONE=America/Chicago,SHOW_SERVER_INFO=true}" \
    --region us-east-1
State: Pending -> (wait) Active, LastUpdateStatus: Successful
FunctionArn: arn:aws:lambda:us-east-1:...:function:cafe-sl-kiro-app

$ aws lambda wait function-active --function-name cafe-sl-kiro-app --region us-east-1

$ aws lambda invoke --function-name cafe-sl-kiro-app \
    --payload '{"rawPath":"/menu","requestContext":{"http":{"method":"GET"},"stage":"$default"}}' \
    --cli-binary-format raw-in-base64-out --region us-east-1 /tmp/kiro-menu-out.json
{ "StatusCode": 200, "ExecutedVersion": "$LATEST" }
statusCode: 200
contains Croissant: True        # OK
```

---

## Step 6 - API Gateway HTTP API cafe-sl-kiro-api

```
$ aws apigatewayv2 create-api --name cafe-sl-kiro-api --protocol-type HTTP --region us-east-1
ApiId: l7c04erfj1
ApiEndpoint: https://l7c04erfj1.execute-api.us-east-1.amazonaws.com

$ aws apigatewayv2 create-integration --api-id l7c04erfj1 \
    --integration-type AWS_PROXY \
    --integration-uri arn:aws:lambda:us-east-1:...:function:cafe-sl-kiro-app \
    --payload-format-version 2.0 --region us-east-1
IntegrationId: 40o7cxm

$ aws apigatewayv2 create-route (x5)
GET /              -> jjuy5c7
GET /menu          -> dr8idjt
POST /order        -> yewilus
GET /orders        -> f27pw7g
GET /images/{file} -> jgug6fa

$ aws apigatewayv2 create-stage --api-id l7c04erfj1 --stage-name '$default' --auto-deploy
{ "StageName": "$default", "AutoDeploy": true }

$ aws lambda add-permission --function-name cafe-sl-kiro-app \
    --statement-id cafe-sl-kiro-apigw-invoke --action lambda:InvokeFunction \
    --principal apigateway.amazonaws.com \
    --source-arn arn:aws:execute-api:us-east-1:...:l7c04erfj1/*
Statement added (Condition ArnLike AWS:SourceArn -> this API only)
```

---

## Step 7 - End-to-end tests (curl against Invoke URL)

API = https://l7c04erfj1.execute-api.us-east-1.amazonaws.com

```
$ curl -s -o /dev/null -w "%{http_code}" $API/                   -> 200  PASS
$ curl -s -o /dev/null -w "%{http_code}" $API/menu               -> 200  PASS
$ curl -s -o /dev/null -w "%{http_code}" $API/orders             -> 200  PASS
$ curl -s -o /dev/null -w "%{http_code}" $API/images/Latte.jpg   -> 200  PASS

$ curl -s -X POST $API/order -d "qty_1=2&qty_7=1"   -> HTTP 200, "Total Amount: $6.00"  PASS
$ curl -s -X POST $API/order -d "qty_9=1&qty_3=2"   -> HTTP 200, "Total Amount: $8.50"  PASS

$ curl -s $API/orders   -> HTTP 200, 2 orders shown ("Total Amount" x2)  PASS

$ aws dynamodb scan --table-name cafe-sl-kiro-orders --select COUNT --region us-east-1
{ "Count": 2 }   PASS

$ aws logs tail /aws/lambda/cafe-sl-kiro-app --since 10m --region us-east-1 | grep order_saved
{"event": "order_saved", "order_id": "20261214-154358-564a", "amount": "6.00", "items": 2}
{"event": "order_saved", "order_id": "20261214-154358-a372", "amount": "8.50", "items": 2}
2 order_saved lines   PASS
```

All step 7 tests PASS.

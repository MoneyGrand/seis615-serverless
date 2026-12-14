# cafe-sl Serverless Verification Log

Read-only verification (plus test orders) of two builds in **us-east-1**.
AWS account ID masked everywhere as `********3132` (last 4 = 3132).
Tools: AWS CLI v2 (`aws-cli/2.37.7`), curl 8.7.1 (`/usr/bin/curl`).
Verified: 2026-12-14.

- Build A (console): `cafe-sl-products`, `cafe-sl-orders`, `cafe-sl-lambda-role`, `cafe-sl-app`, `cafe-sl-api` (ApiId `xxt81dmxz3`)
- Build B (Kiro): `cafe-sl-kiro-products`, `cafe-sl-kiro-orders`, `cafe-sl-kiro-lambda-role`, `cafe-sl-kiro-app`, `cafe-sl-kiro-api` (ApiId `l7c04erfj1`)

Invoke URLs:
- Console: https://xxt81dmxz3.execute-api.us-east-1.amazonaws.com
- Kiro:    https://l7c04erfj1.execute-api.us-east-1.amazonaws.com

No AWS resource was created, modified, or deleted. The only writes were test orders placed through each API (one valid order per build; the empty-order test was rejected and wrote nothing).

---

## Step 1 - DynamoDB

Both builds, both tables: `TableStatus = ACTIVE`, `BillingMode = PAY_PER_REQUEST`.
Key schema: products = `product_id` (N, HASH); orders = `order_id` (S, HASH).

```
$ aws dynamodb describe-table --table-name <table> --region us-east-1 --query 'Table.{Status,Keys,Attrs,Billing}'
products (both): Status ACTIVE, HASH product_id (N), PAY_PER_REQUEST
orders   (both): Status ACTIVE, HASH order_id  (S), PAY_PER_REQUEST

$ aws dynamodb scan --table-name <products> --select COUNT
cafe-sl-products:       Count 9
cafe-sl-kiro-products:  Count 9

$ aws dynamodb scan --table-name <orders> --select COUNT   (baseline before tests)
cafe-sl-orders:       Count 2
cafe-sl-kiro-orders:  Count 2
```

## Step 2 - IAM

Both roles: trust principal `lambda.amazonaws.com` (sts:AssumeRole); attached managed policy
`AWSLambdaBasicExecutionRole`; one inline DynamoDB policy.

```
Console inline cafe-sl-dynamodb-access (Sid CafeTablesOnly):
  Actions: GetItem, PutItem, Scan, Query
  Resource: table/cafe-sl-products, table/cafe-sl-orders   (account wildcard :*: in ARN)

Kiro inline cafe-sl-kiro-dynamodb-access (Sid CafeSlKiroTablesOnly):
  Actions: GetItem, PutItem, Scan, Query
  Resource: table/cafe-sl-kiro-products, table/cafe-sl-kiro-orders   (explicit account ********3132)
```
Both restrict to exactly the 4 actions on only that build's two tables. (Console ARNs use `:*:`
for the account segment; Kiro uses the explicit account. Both still scope to the right two tables.)

## Step 3 - Lambda configuration + invoke policy

```
                     Console (cafe-sl-app)      Kiro (cafe-sl-kiro-app)
Runtime              python3.14                 python3.13
Architecture         arm64                      arm64
Memory               256 MB                     256 MB
Timeout              10 s                       10 s
State                Active                     Active
VpcConfig            null (no VPC)              null (no VPC)
Handler              lambda_function.lambda_handler (both)
Env PRODUCTS_TABLE   cafe-sl-products           cafe-sl-kiro-products
Env ORDERS_TABLE     cafe-sl-orders             cafe-sl-kiro-orders
Env CURRENCY=$, TIME_ZONE=America/Chicago, SHOW_SERVER_INFO=true  (both)

get-policy: principal apigateway.amazonaws.com, action lambda:InvokeFunction
  Console source-arn: arn:aws:execute-api:us-east-1:********3132:xxt81dmxz3/*/*/<route>  (5 per-route statements)
  Kiro    source-arn: arn:aws:execute-api:us-east-1:********3132:l7c04erfj1/*
Each is limited to that build's own API id.
```

## Step 4 - Lambda direct invoke (/menu)

```
$ aws lambda invoke --function-name <fn> \
    --payload '{"rawPath":"/menu","requestContext":{"http":{"method":"GET"},"stage":"$default"}}' ...
Console: statusCode 200, body contains "Croissant"  -> PASS
Kiro:    statusCode 200, body contains "Croissant"  -> PASS
```

## Step 5 - API Gateway

```
get-apis:   cafe-sl-api (xxt81dmxz3), cafe-sl-kiro-api (l7c04erfj1); ProtocolType HTTP (both)
get-routes (both): GET /, GET /menu, POST /order, GET /orders, GET /images/{file}  (5 routes)
get-integrations (both): AWS_PROXY, payload 2.0, target = that build's own function
    (console has 5 integrations, one per route; kiro reuses one integration - both valid)
get-stages (both): $default, AutoDeploy true
```

## Step 6 - HTTP tests (curl)

```
GET status codes (both builds identical):
  /               200
  /menu           200
  /orders         200
  /images/Latte.jpg  200
  /nope           404
Content-Type /images/Latte.jpg = image/jpeg  (both)

POST /order "qty_2=3&qty_8=1":
  Console: HTTP 200, "Total Amount: $6.00"  -> PASS
  Kiro:    HTTP 200, "Total Amount: $6.00"  -> PASS

POST /order "qty_3=0" (empty order):
  Console: HTTP 400  -> PASS
  Kiro:    HTTP 400  -> PASS

New order number appears in GET /orders:
  Console order 20261214-160706-9837  -> found (1)
  Kiro    order 20261214-160716-db4d  -> found (1)

Orders scan count delta (= +1 exactly):
  Console: 2 -> 3
  Kiro:    2 -> 3

Server info on /menu shows correct function name:
  Console /menu -> "cafe-sl-app"
  Kiro    /menu -> "cafe-sl-kiro-app"
```

## Step 7 - Isolation

```
Console order 20261214-160706-9837:  present in cafe-sl-orders,      absent in cafe-sl-kiro-orders
Kiro    order 20261214-160716-db4d:  present in cafe-sl-kiro-orders, absent in cafe-sl-orders
=> Each build writes only to its own orders table. PASS both.
```

## Step 8 - Scaling (30 concurrent GET /menu via xargs -P 10)

```
HTTP 200 returned: Console 30/30 ; Kiro 30/30

CloudWatch AWS/Lambda (last 15 min, after aggregation settled):
                       Console        Kiro
  Invocations (Sum)    40             40
  ConcurrentExecutions 9 (max)        9 (max)
  Errors (Sum)         0              0
  Duration (Avg ms)    ~49            ~40
Distinct active log streams (last 15m): Console 10, Kiro 9.
Max concurrent executions = 9 and ~9-10 parallel log streams => Lambda auto-scaled to
multiple execution environments to serve the burst, with zero errors. PASS both.
```

## Step 9 - Logs (aws logs tail --since 30m)

```
order_saved lines:
  cafe-sl-app:      {"event":"order_saved","order_id":"20261214-160706-9837","amount":"6.00","items":2}
  cafe-sl-kiro-app: {"event":"order_saved","order_id":"20261214-160716-db4d","amount":"6.00","items":2}
                    (plus two earlier kiro orders from the build step)
error lines (ERROR/Traceback/Exception): 0 for both functions.
The empty order (HTTP 400) produced no order_saved line - rejected before any write.
```

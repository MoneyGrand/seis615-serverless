# SEIS 615 – Serverless Café (cafe-sl)

The café web application from earlier SEIS 615 assignments, rebuilt as a **serverless** application on AWS.
There are no EC2 instances, load balancers, Auto Scaling groups, RDS databases, VPCs or NAT gateways.

```
Customer (browser / curl)
        │  HTTPS
        ▼
Amazon API Gateway (HTTP API: cafe-sl-api, $default stage)
        │  Lambda proxy integration (payload v2.0)
        ▼
AWS Lambda (Event Function: cafe-sl-app, Python 3.14)
        │  boto3 (IAM role cafe-sl-lambda-role)
        ▼
Amazon DynamoDB (cafe-sl-products, cafe-sl-orders, on-demand)
```

**Author:** Nhia Vang  
**Course:** SEIS 615, University of St. Thomas  
**Region:** us-east-1 (US East, N. Virginia)

---

## What changed from the server-based version

| Server-based café (CloudFormation assignment) | Serverless café (this repository) |
|---|---|
| Application Load Balancer + target group | API Gateway HTTP API (managed HTTPS endpoint) |
| EC2 Auto Scaling group running Apache + PHP | One Lambda Event Function (`lambda_function.py`) |
| RDS MariaDB: `product`, `order`, `order_item` tables | DynamoDB: `cafe-sl-products`, `cafe-sl-orders` (order items stored as a list inside each order) |
| Secrets Manager `/cafe/*` (DB URL, user, password…) | Lambda environment variables. No database password, because the IAM role grants table access |
| `serverInfo.php` (EC2 instance metadata) | Server Information table showing the Lambda execution environment |
| VPC, subnets, NAT gateways, bastion host | Not needed: Lambda and DynamoDB are regional managed services |
| Scaling with CPU target tracking | Lambda scales automatically per request |

## Repository contents

| File | Purpose |
|---|---|
| `lambda_function.py` | Lambda handler that serves every page of the café |
| `images/` | Café pictures (resized), served by the Lambda through `GET /images/{file}` |
| `products.json` | The 9 menu products in DynamoDB `batch-write-item` format (from the original `create-db.sql`) |
| `cafe-sl-dynamodb-policy.json` | Least-privilege inline policy for the Lambda role (two tables, four actions) |
| `README.md` | This file |

## Routes

| Method | Path | Original PHP page | What it does |
|---|---|---|---|
| GET | `/` | `index.php` | Home page, About Us, Contact Us |
| GET | `/menu` | `menu.php` | Menu by group (Pastries, Drinks) with an order form and live total |
| POST | `/order` | `processOrder.php` | Saves the order to DynamoDB and shows the confirmation |
| GET | `/orders` | `orderHistory.php` | All orders, newest first, with their items |
| GET | `/images/{file}` | `images/*.jpg` | Returns a bundled picture (base64, binary response) |

Design notes:
- **Prices come from DynamoDB, not the browser.** The form sends only product IDs and quantities (`qty_<id>`), so a modified form cannot change prices.
- **Order IDs** are generated as `YYYYMMDD-HHMMSS-xxxx`, because DynamoDB has no AUTO_INCREMENT.
- **Output is HTML-escaped**, and the image route rejects path tricks such as `../`.
- **Errors** produce a friendly page, and the details are logged as JSON to CloudWatch Logs.

## Data model

**cafe-sl-products** (partition key `product_id`, Number)
```json
{ "product_id": 1, "product_name": "Croissant", "description": "Fresh, buttery and fluffy... Simply delicious!",
  "price": 1.50, "product_group": "Pastries", "product_group_number": 1, "image_url": "images/Croissants.jpg" }
```

**cafe-sl-orders** (partition key `order_id`, String)
```json
{ "order_id": "20261214-153012-a3f9", "order_date_time": "2026-12-14 15:30:12", "time_zone": "America/Chicago",
  "amount": 6.50,
  "items": [ { "product_id": 1, "product_name": "Croissant", "price": 1.50, "quantity": 2, "amount": 3.00 },
             { "product_id": 9, "product_name": "Latte",     "price": 3.50, "quantity": 1, "amount": 3.50 } ] }
```

## Lambda configuration

| Setting | Value |
|---|---|
| Function type | Event Function |
| Runtime / handler | Python 3.14 (console build; Kiro build used 3.13) / `lambda_function.lambda_handler` |
| Memory / timeout | 256 MB / 10 seconds |
| Execution role | `cafe-sl-lambda-role` = `AWSLambdaBasicExecutionRole` + inline `cafe-sl-dynamodb-access` |
| VPC / Function URL | None (API Gateway is the only entry point) |

Environment variables:

| Key | Value |
|---|---|
| `PRODUCTS_TABLE` | `cafe-sl-products` |
| `ORDERS_TABLE` | `cafe-sl-orders` |
| `CURRENCY` | `$` |
| `TIME_ZONE` | `America/Chicago` |
| `SHOW_SERVER_INFO` | `true` |

## Deploy (AWS CLI summary)

The step-by-step console instructions are in the submitted runbook report. These are the equivalent CLI commands:

```bash
REGION=us-east-1
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)

# 1. DynamoDB tables
aws dynamodb create-table --table-name cafe-sl-products \
  --attribute-definitions AttributeName=product_id,AttributeType=N \
  --key-schema AttributeName=product_id,KeyType=HASH --billing-mode PAY_PER_REQUEST
aws dynamodb create-table --table-name cafe-sl-orders \
  --attribute-definitions AttributeName=order_id,AttributeType=S \
  --key-schema AttributeName=order_id,KeyType=HASH --billing-mode PAY_PER_REQUEST
aws dynamodb wait table-exists --table-name cafe-sl-orders

# 2. Menu data
aws dynamodb batch-write-item --request-items file://products.json

# 3. IAM role
aws iam create-role --role-name cafe-sl-lambda-role --assume-role-policy-document \
  '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
aws iam attach-role-policy --role-name cafe-sl-lambda-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
aws iam put-role-policy --role-name cafe-sl-lambda-role --policy-name cafe-sl-dynamodb-access \
  --policy-document file://cafe-sl-dynamodb-policy.json

# 4. Lambda (package the code and images)
zip -r cafe-sl-app.zip lambda_function.py images
aws lambda create-function --function-name cafe-sl-app --runtime python3.13 --architectures arm64 \
  --handler lambda_function.lambda_handler --zip-file fileb://cafe-sl-app.zip \
  --role arn:aws:iam::$ACCOUNT:role/cafe-sl-lambda-role --memory-size 256 --timeout 10 \
  --environment 'Variables={PRODUCTS_TABLE=cafe-sl-products,ORDERS_TABLE=cafe-sl-orders,CURRENCY=$,TIME_ZONE=America/Chicago,SHOW_SERVER_INFO=true}'

# 5. HTTP API with one Lambda integration and five routes
API_ID=$(aws apigatewayv2 create-api --name cafe-sl-api --protocol-type HTTP --query ApiId --output text)
INT_ID=$(aws apigatewayv2 create-integration --api-id $API_ID --integration-type AWS_PROXY \
  --integration-uri arn:aws:lambda:$REGION:$ACCOUNT:function:cafe-sl-app \
  --payload-format-version 2.0 --query IntegrationId --output text)
for R in "GET /" "GET /menu" "POST /order" "GET /orders" "GET /images/{file}"; do
  aws apigatewayv2 create-route --api-id $API_ID --route-key "$R" --target integrations/$INT_ID
done
aws apigatewayv2 create-stage --api-id $API_ID --stage-name '$default' --auto-deploy
aws lambda add-permission --function-name cafe-sl-app --statement-id apigw-invoke \
  --action lambda:InvokeFunction --principal apigateway.amazonaws.com \
  --source-arn "arn:aws:execute-api:$REGION:$ACCOUNT:$API_ID/*"

echo "Open: https://$API_ID.execute-api.$REGION.amazonaws.com/"
```

## Verify

```bash
API=$(aws apigatewayv2 get-apis --query "Items[?Name=='cafe-sl-api'].ApiEndpoint" --output text)

curl -s -o /dev/null -w "%{http_code}\n" $API/                 # 200
curl -s $API/menu | grep -o "Croissant"                         # Croissant
curl -s -X POST -d "qty_1=2&qty_7=1" $API/order | grep -o "Total Amount: [^<]*"   # Total Amount: $6.00
curl -s $API/orders | grep -c "Order Number"                    # number of orders
aws dynamodb scan --table-name cafe-sl-orders --select COUNT
aws logs tail /aws/lambda/cafe-sl-app --since 15m
```

In a browser, open the API endpoint and go through Home → Menu → Submit Order → Order History.

## AI agent implementation

The same architecture was also built, verified and deleted by **Kiro CLI** with natural-language prompts. Kiro's resources use the `cafe-sl-kiro-*` prefix so they stay separate from the console build. The prompts, the environment settings (agent version, model, tools) and the outputs are documented in the runbook report.

## Clean up

```bash
API_ID=$(aws apigatewayv2 get-apis --query "Items[?Name=='cafe-sl-api'].ApiId" --output text)
aws apigatewayv2 delete-api --api-id $API_ID
aws lambda delete-function --function-name cafe-sl-app
aws logs delete-log-group --log-group-name /aws/lambda/cafe-sl-app
aws dynamodb delete-table --table-name cafe-sl-products
aws dynamodb delete-table --table-name cafe-sl-orders
aws iam delete-role-policy --role-name cafe-sl-lambda-role --policy-name cafe-sl-dynamodb-access
aws iam detach-role-policy --role-name cafe-sl-lambda-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
aws iam delete-role --role-name cafe-sl-lambda-role
```

## Cost

At class-project volume, all of this stays within the AWS Free Tier: Lambda (1M requests/month), API Gateway HTTP API, and DynamoDB on-demand with a few KB of data. Nothing runs or costs money while it's idle, unlike the earlier NAT gateways, EC2 instances and RDS.

## References

- Course café application and database script: https://github.com/rclc/cafe-app
- AWS Lambda Developer Guide: https://docs.aws.amazon.com/lambda/latest/dg/welcome.html
- API Gateway HTTP API Lambda proxy integrations: https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-lambda.html
- Amazon DynamoDB Developer Guide: https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Introduction.html
- Boto3 DynamoDB documentation: https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/dynamodb.html

Images and page text come from the AWS Academy café sample application used in the course.

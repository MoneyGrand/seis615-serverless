# cafe-sl Serverless Cleanup Log

Region: **us-east-1**. AWS account ID masked as `********3132` (last 4 = 3132).
Tool: AWS CLI v2 (`aws-cli/2.37.7`), curl 8.7.1. Date: 2026-12-14.

Deleted exactly two builds (Console + Kiro). Protected resources (default VPCs, IAM users/keys,
AWSServiceRoleFor* roles, s3crr_* roles, S3 bucket cf-templates-*, and anything not listed) were
not touched.

---

## Phase 1 - Inventory (all confirmed present)

| Type | Name | Build | ID / ARN |
|------|------|-------|----------|
| API Gateway (HTTP) | cafe-sl-api | Console | xxt81dmxz3 |
| Lambda | cafe-sl-app | Console | arn:aws:lambda:us-east-1:********3132:function:cafe-sl-app |
| Log group | /aws/lambda/cafe-sl-app | Console | - |
| DynamoDB | cafe-sl-products | Console | arn:aws:dynamodb:us-east-1:********3132:table/cafe-sl-products |
| DynamoDB | cafe-sl-orders | Console | arn:aws:dynamodb:us-east-1:********3132:table/cafe-sl-orders |
| IAM role | cafe-sl-lambda-role | Console | arn:aws:iam::********3132:role/cafe-sl-lambda-role (inline cafe-sl-dynamodb-access) |
| API Gateway (HTTP) | cafe-sl-kiro-api | Kiro | l7c04erfj1 |
| Lambda | cafe-sl-kiro-app | Kiro | arn:aws:lambda:us-east-1:********3132:function:cafe-sl-kiro-app |
| Log group | /aws/lambda/cafe-sl-kiro-app | Kiro | - |
| DynamoDB | cafe-sl-kiro-products | Kiro | arn:aws:dynamodb:us-east-1:********3132:table/cafe-sl-kiro-products |
| DynamoDB | cafe-sl-kiro-orders | Kiro | arn:aws:dynamodb:us-east-1:********3132:table/cafe-sl-kiro-orders |
| IAM role | cafe-sl-kiro-lambda-role | Kiro | arn:aws:iam::********3132:role/cafe-sl-kiro-lambda-role (inline cafe-sl-kiro-dynamodb-access) |

---

## Phase 2 - Delete

### Console build
```
$ aws apigatewayv2 get-apis --query "Items[?Name=='cafe-sl-api'].ApiId" --output text
xxt81dmxz3
$ aws apigatewayv2 delete-api --api-id xxt81dmxz3 --region us-east-1
OK (routes, integration, $default stage removed with the API)

$ aws lambda delete-function --function-name cafe-sl-app --region us-east-1
{ "StatusCode": 204 }

$ aws logs delete-log-group --log-group-name /aws/lambda/cafe-sl-app --region us-east-1
OK

$ aws dynamodb delete-table --table-name cafe-sl-products --region us-east-1   -> DELETING
$ aws dynamodb delete-table --table-name cafe-sl-orders   --region us-east-1   -> DELETING
$ aws dynamodb wait table-not-exists --table-name cafe-sl-products   -> gone
$ aws dynamodb wait table-not-exists --table-name cafe-sl-orders     -> gone

$ aws iam delete-role-policy  --role-name cafe-sl-lambda-role --policy-name cafe-sl-dynamodb-access   -> OK
$ aws iam detach-role-policy  --role-name cafe-sl-lambda-role --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole   -> OK
$ aws iam delete-role         --role-name cafe-sl-lambda-role   -> OK
```

### Kiro build
```
$ aws apigatewayv2 get-apis --query "Items[?Name=='cafe-sl-kiro-api'].ApiId" --output text
l7c04erfj1
$ aws apigatewayv2 delete-api --api-id l7c04erfj1 --region us-east-1
OK (routes, integration, $default stage removed with the API)

$ aws lambda delete-function --function-name cafe-sl-kiro-app --region us-east-1
{ "StatusCode": 204 }

$ aws logs delete-log-group --log-group-name /aws/lambda/cafe-sl-kiro-app --region us-east-1
OK

$ aws dynamodb delete-table --table-name cafe-sl-kiro-products --region us-east-1   -> DELETING
$ aws dynamodb delete-table --table-name cafe-sl-kiro-orders   --region us-east-1   -> DELETING
$ aws dynamodb wait table-not-exists --table-name cafe-sl-kiro-products   -> gone
$ aws dynamodb wait table-not-exists --table-name cafe-sl-kiro-orders     -> gone

$ aws iam delete-role-policy  --role-name cafe-sl-kiro-lambda-role --policy-name cafe-sl-kiro-dynamodb-access   -> OK
$ aws iam detach-role-policy  --role-name cafe-sl-kiro-lambda-role --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole   -> OK
$ aws iam delete-role         --role-name cafe-sl-kiro-lambda-role   -> OK
```

---

## Phase 3 - Verify (nothing named cafe-sl remains)

```
$ aws apigatewayv2 get-apis  ... [?starts_with(Name,'cafe-sl')]           -> []
$ aws lambda list-functions  ... [?starts_with(FunctionName,'cafe-sl')]   -> []
$ aws dynamodb list-tables   ... [?starts_with(@,'cafe-sl')]              -> []
$ aws logs describe-log-groups --log-group-name-prefix /aws/lambda/cafe-sl -> []
$ aws iam list-roles         ... [?starts_with(RoleName,'cafe-sl')]       -> []

$ curl https://xxt81dmxz3.execute-api.us-east-1.amazonaws.com/menu  -> curl exit 6 (could not resolve host) = gone
$ curl https://l7c04erfj1.execute-api.us-east-1.amazonaws.com/menu  -> curl exit 6 (could not resolve host) = gone
```

---

## Final status

| Resource type | Name | Build | Status |
|---|---|---|---|
| API Gateway (HTTP) | cafe-sl-api | Console | DELETED |
| Lambda | cafe-sl-app | Console | DELETED |
| Log group | /aws/lambda/cafe-sl-app | Console | DELETED |
| DynamoDB table | cafe-sl-products | Console | DELETED |
| DynamoDB table | cafe-sl-orders | Console | DELETED |
| IAM role | cafe-sl-lambda-role | Console | DELETED |
| API Gateway (HTTP) | cafe-sl-kiro-api | Kiro | DELETED |
| Lambda | cafe-sl-kiro-app | Kiro | DELETED |
| Log group | /aws/lambda/cafe-sl-kiro-app | Kiro | DELETED |
| DynamoDB table | cafe-sl-kiro-products | Kiro | DELETED |
| DynamoDB table | cafe-sl-kiro-orders | Kiro | DELETED |
| IAM role | cafe-sl-kiro-lambda-role | Kiro | DELETED |

Phase 3: no cafe-sl APIs, functions, tables, log groups, or roles remain; both old Invoke URLs no longer resolve.

Billing statement: Nothing from this assignment (either build) is still running or billing. All
compute, storage, logs, and APIs for both builds are deleted. Protected resources were untouched.

"""
cafe-sl-app - Serverless version of the SEIS 615 cafe web application.

Architecture:  Customer -> Amazon API Gateway (HTTP API) -> AWS Lambda -> Amazon DynamoDB

This single Lambda function replaces the PHP pages that ran on EC2 behind the ALB:
    GET  /                -> index.php         (home page)
    GET  /menu            -> menu.php          (product menu + order form)
    POST /order           -> processOrder.php  (save order, show confirmation)
    GET  /orders          -> orderHistory.php  (all orders, newest first)
    GET  /images/{file}   -> images/*.jpg      (static pictures bundled in this package)

What replaced what:
    RDS MariaDB tables product/order/order_item -> DynamoDB tables cafe-sl-products and
        cafe-sl-orders (order items are stored as a list inside each order item).
    Secrets Manager /cafe/* parameters -> Lambda environment variables. No DB password
        is needed: the Lambda execution role grants access to the two tables only.
    EC2 instance metadata (serverInfo.php) -> Lambda context information.

Environment variables:
    PRODUCTS_TABLE    default cafe-sl-products
    ORDERS_TABLE      default cafe-sl-orders
    CURRENCY          default $
    TIME_ZONE         default America/Chicago
    SHOW_SERVER_INFO  default true
"""

import base64
import html
import json
import mimetypes
import os
import secrets
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from urllib.parse import parse_qs

import boto3

# ---------------------------------------------------------------------------
# Configuration (read once per execution environment, i.e. once per cold start)
# ---------------------------------------------------------------------------
PRODUCTS_TABLE = os.environ.get("PRODUCTS_TABLE", "cafe-sl-products")
ORDERS_TABLE = os.environ.get("ORDERS_TABLE", "cafe-sl-orders")
CURRENCY = os.environ.get("CURRENCY", "$")
TIME_ZONE = os.environ.get("TIME_ZONE", "America/Chicago")
SHOW_SERVER_INFO = os.environ.get("SHOW_SERVER_INFO", "true").lower() == "true"

dynamodb = boto3.resource("dynamodb")
products_table = dynamodb.Table(PRODUCTS_TABLE)
orders_table = dynamodb.Table(ORDERS_TABLE)

HERE = os.path.dirname(os.path.abspath(__file__))
COLD_START_TIME = datetime.now(timezone.utc)
invocation_count = 0  # how many requests this execution environment has served

try:
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo(TIME_ZONE)
except Exception:  # fall back to US Central standard time if tz data is missing
    LOCAL_TZ = timezone(timedelta(hours=-6), "CST")

MAX_QUANTITY = 15  # same limit as the original menu form


# ---------------------------------------------------------------------------
# Shared page layout (same look as the original styles.css / menu.css)
# ---------------------------------------------------------------------------
CSS = """
html { box-sizing: border-box; }
*, *:before, *:after { box-sizing: inherit; }
.bodyStyle { width: 960px; margin: 0 auto; overflow: auto;
  font-family: 'Lucida Grande', 'Lucida Sans Unicode', sans-serif; font-size: 15px; }
.center { text-align: center; }
p.center { text-align: center; margin-top: 5px; margin-bottom: 5px; }
hr { clear: both; }
.mainHeader { font-family: "Comic Sans MS", cursive; font-size: 60px; line-height: 66px;
  color: #000; text-align: center; }
.cursiveText { font-family: "Comic Sans MS", cursive; font-size: 18px; line-height: 24px;
  color: #000; text-align: center; }
.topnav { background-color: orange; height: 31px; text-align: center; }
.topnav a { color: white; font-size: 20px; padding: 0 16px; text-decoration: none; }
.topnav a:hover { background-color: #ddd; color: black; }
.topnav a.active { background-color: aquamarine; color: black; }
.column { float: left; width: 33.3%; margin-bottom: 16px; padding: 0 8px; }
.card { box-shadow: 0 4px 8px 0 rgba(0,0,0,0.2); height: 350px; line-height: 20px; }
.card img { width: 100%; height: 170px; object-fit: cover; }
.container { padding: 0 16px; }
.container::after { content: ""; clear: both; display: table; }
.productTitle { text-align: center; font-size: 18px; margin-bottom: 5px; }
.button { border: none; outline: 0; display: inline-block; padding: 8px; color: white;
  background-color: gray; text-align: center; cursor: pointer; width: 100%; }
.button:hover { background-color: #555; }
.serverInfo { margin: 0 auto; border-collapse: collapse; font-size: 13px; }
.serverInfo td { border: 1px solid #ccc; padding: 2px 8px; }
table.orders { width: 80%; margin: 0 auto; }
.error { color: #b00020; text-align: center; }
"""


def esc(value):
    """HTML-escape any value before putting it on a page."""
    return html.escape(str(value))


def money(amount):
    return f"{CURRENCY}{Decimal(amount):,.2f}"


def server_info(context):
    """Serverless replacement for serverInfo.php (which showed EC2 instance metadata)."""
    if not SHOW_SERVER_INFO or context is None:
        return ""
    rows = [
        ("Function", f"{context.function_name} (version {context.function_version})"),
        ("Region", os.environ.get("AWS_REGION", "unknown")),
        ("Memory", f"{context.memory_limit_in_mb} MB"),
        ("Execution environment (log stream)", context.log_stream_name),
        ("Environment started (UTC)", COLD_START_TIME.strftime("%Y-%m-%d %H:%M:%S")),
        ("Requests served by this environment", invocation_count),
        ("Request ID", context.aws_request_id),
    ]
    cells = "".join(f"<tr><td><b>{esc(k)}</b></td><td>{esc(v)}</td></tr>" for k, v in rows)
    return f'<div class="center"><p><b>Server Information</b></p><table class="serverInfo">{cells}</table></div>'


def page(title, body, context, active=""):
    def link(href, label):
        cls = ' class="active"' if href == active else ""
        return f'<a href="{href}"{cls}>{label}</a>'

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>{CSS}</style>
</head>
<body class="bodyStyle">
<div id="header" class="mainHeader"><hr><div class="center">Caf&eacute;</div></div>
<br>
{server_info(context)}
<hr>
<div class="topnav">{link("/", "Home")}{link("/menu", "Menu")}{link("/orders", "Order History")}</div>
<hr>
{body}
<div id="Copyright" class="center">
<h5>Serverless edition: Amazon API Gateway + AWS Lambda + Amazon DynamoDB</h5>
<h5>&copy; 2020, Amazon Web Services, Inc. or its Affiliates. All rights reserved.</h5>
</div>
</body>
</html>"""


def html_response(body, status=200):
    return {
        "statusCode": status,
        "headers": {"Content-Type": "text/html; charset=UTF-8", "Cache-Control": "no-store"},
        "body": body,
    }


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------
def get_products():
    """Read all products (9 rows) and sort them like the original SQL ORDER BY."""
    items, kwargs = [], {}
    while True:
        resp = products_table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return sorted(items, key=lambda p: (int(p.get("product_group_number", 1)), int(p["product_id"])))


def get_orders():
    items, kwargs = [], {}
    while True:
        resp = orders_table.scan(**kwargs)
        items.extend(resp.get("Items", []))
        if "LastEvaluatedKey" not in resp:
            break
        kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
    return sorted(items, key=lambda o: o["order_date_time"], reverse=True)


def new_order_id(now_local):
    """DynamoDB has no AUTO_INCREMENT, so build a unique, sortable order ID."""
    return now_local.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def home_page(context):
    body = """
<div id="mainContent" class="center">
  <table><tr>
    <td><img src="/images/Coffee-and-Pastries.jpg" width="470"></td>
    <td><img src="/images/Cake-Vitrine.jpg" width="450"></td>
  </tr></table>
  <hr>
  <p>Our caf&eacute; offers an assortment of delicious and delectable pastries and coffees that will put
  a smile on your face. From cookies to croissants, tarts and cakes, each treat is especially prepared
  to excite your tastebuds and brighten your day!</p>
  <br>
  <table><tr>
    <td bgcolor="aquamarine"><div class="cursiveText">Frank bakes a rich variety of cookies. Try them all!</div>
      <img src="/images/Cookies.jpg" width="300"></td>
    <td bgcolor="orange"><table><tr>
      <td><img src="/images/Cup-of-Hot-Chocolate.jpg" width="200"></td>
      <td class="cursiveText">Tea,<br>Coffee,<br>Lattes,<br> and Hot Chocolate.<br>Yes, we have it!</td>
    </tr></table></td>
    <td bgcolor="aquamarine"><div class="cursiveText">Our tarts are always <br> a customer favorite!<br><br></div>
      <img src="/images/Strawberry-Tarts.jpg" width="170"> <img src="/images/Strawberry-Blueberry-Tarts.jpg" width="170"></td>
  </tr></table>
  <hr>
</div>
<div id="aboutUs" class="center">
  <h2>About Us</h2>
  <table><tr>
    <td><img src="/images/Frank-Martha.jpg" width="400"></td>
    <td><p>Frank and Martha have been adding sweetness to their customers' lives since 2020. Frank's recipes
    have been passed down from his mother and use simple and fresh ingredients to produce delightful flavors.
    Both of them will personally greet you with a welcoming smile when you visit!</p></td>
  </tr></table>
  <hr>
</div>
<div id="contactUs" class="center">
  <h2>Contact Us</h2>
  <img src="/images/Coffee-Shop.jpg" width="120">
  <p>123 Any Street<br>Any Town, USA<br><br>Tel: +1-800-555-0193</p>
  <h3>Hours</h3>
  <div>Weekdays: 6:00am - 6:00pm<br>Saturday: 7:00am - 7:00pm<br>Closed on Sundays</div>
</div>
"""
    return html_response(page("Café!", body, context, "/"))


def menu_page(context):
    products = get_products()
    if not products:
        body = '<br><p class="center">There are no items on the menu.</p>'
        return html_response(page("Café Menu", body, context, "/menu"))

    parts = ['<form id="orderForm" action="/order" method="post" onsubmit="return validateOrder()">']
    previous_group = None
    for p in products:
        if p.get("product_group") != previous_group:
            parts.append(f'<hr><div class="cursiveText"><p>{esc(p.get("product_group", ""))}</p></div>')
            previous_group = p.get("product_group")
        pid = int(p["product_id"])
        price = Decimal(p["price"])
        parts.append(f"""
  <div class="column"><div class="card">
    <img src="/{esc(p.get('image_url', 'images/default-image.jpg'))}">
    <div class="container">
      <h2 class="productTitle">{esc(p['product_name'])}</h2>
      <p class="center">{money(price)}</p>
      <p class="center">{esc(p.get('description', ''))}</p>
      <div class="center">Quantity:
        <input name="qty_{pid}" type="number" min="0" max="{MAX_QUANTITY}" value="0"
               data-price="{price:.2f}" oninput="updateTotal()">
      </div><br>
    </div>
  </div></div>""")
    parts.append(f"""
<div><p class="center">Order Total: {esc(CURRENCY)}<span id="orderTotal">0.00</span></p></div>
<br><input type="submit" value="Submit Order" class="button">
<br><br><input type="reset" value="Reset Order" class="button" onclick="setTimeout(updateTotal, 0)">
</form>
<script>
function calculateOrderTotal() {{
  let total = 0;
  document.querySelectorAll('input[data-price]').forEach(function (q) {{
    total += (parseInt(q.value, 10) || 0) * parseFloat(q.dataset.price);
  }});
  return total;
}}
function updateTotal() {{
  document.getElementById('orderTotal').textContent = calculateOrderTotal().toFixed(2);
}}
function validateOrder() {{
  if (calculateOrderTotal() <= 0) {{ alert('Please select at least one item to buy.'); return false; }}
  return true;
}}
</script>""")
    return html_response(page("Café Menu", "\n".join(parts), context, "/menu"))


def order_table(order):
    rows = "".join(
        f'<tr><td align="center">{esc(i["product_name"])}</td>'
        f'<td align="center">{money(i["price"])}</td>'
        f'<td align="center">{int(i["quantity"])}</td>'
        f'<td align="center">{money(i["amount"])}</td></tr>'
        for i in order["items"]
    )
    stamp = order["order_date_time"]
    return (
        f'<div><p class="center"><b>Order Number: {esc(order["order_id"])}&nbsp;&nbsp;&nbsp;&nbsp;'
        f'Date: {esc(stamp[:10])}&nbsp;&nbsp;&nbsp;&nbsp;Time: {esc(stamp[11:19])}&nbsp;&nbsp;&nbsp;&nbsp;'
        f'Total Amount: {money(order["amount"])}</b></p>'
        f'<table class="orders"><tr><th>Item</th><th>Price</th><th>Quantity</th><th>Amount</th></tr>'
        f"{rows}</table></div>"
    )


def process_order(event, context):
    # API Gateway HTTP APIs usually base64-encode form posts.
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    form = parse_qs(raw)

    # Prices always come from DynamoDB, never from the browser.
    products = {int(p["product_id"]): p for p in get_products()}
    items, total = [], Decimal("0.00")
    for key, values in form.items():
        if not key.startswith("qty_"):
            continue
        try:
            pid, qty = int(key[4:]), int(values[0])
        except ValueError:
            continue
        if qty <= 0 or pid not in products:
            continue
        qty = min(qty, MAX_QUANTITY)
        price = Decimal(products[pid]["price"])
        amount = (price * qty).quantize(Decimal("0.01"))
        total += amount
        items.append({
            "product_id": pid,
            "product_name": products[pid]["product_name"],
            "price": price,
            "quantity": qty,
            "amount": amount,
        })

    if not items:
        body = ('<div class="cursiveText"><p>Order Confirmation</p></div>'
                '<p class="error">Please select at least one item to buy.</p>'
                '<p class="center"><a href="/menu">Back to the menu</a></p>')
        return html_response(page("Café Order", body, context), 400)

    items.sort(key=lambda i: i["product_id"])
    now_local = datetime.now(LOCAL_TZ)
    order = {
        "order_id": new_order_id(now_local),
        "order_date_time": now_local.strftime("%Y-%m-%d %H:%M:%S"),
        "time_zone": TIME_ZONE,
        "amount": total,
        "items": items,
    }
    orders_table.put_item(Item=order)
    print(json.dumps({"event": "order_saved", "order_id": order["order_id"],
                      "amount": str(total), "items": len(items)}))

    body = ('<div class="cursiveText"><p>Order Confirmation</p></div>'
            '<p class="center">Thank you for your order! It will be available for pickup within 15 minutes. '
            'Your order number and details are shown below.</p>' + order_table(order))
    return html_response(page("Café Order Confirmation", body, context))


def order_history_page(context):
    orders = get_orders()
    if orders:
        body = "<hr>".join(order_table(o) for o in orders) + "<hr>"
    else:
        body = '<p class="center">You have no orders at this time.</p>'
    body = '<div class="cursiveText"><p>Order History</p></div>' + body
    return html_response(page("Café Order History", body, context, "/orders"))


def image_file(path):
    name = os.path.basename(path)  # blocks ../ path tricks
    full = os.path.join(HERE, "images", name)
    if not name or not os.path.isfile(full):
        return {"statusCode": 404, "headers": {"Content-Type": "text/plain"}, "body": "Not found"}
    with open(full, "rb") as f:
        data = f.read()
    return {
        "statusCode": 200,
        "headers": {"Content-Type": mimetypes.guess_type(name)[0] or "application/octet-stream",
                    "Cache-Control": "public, max-age=86400"},
        "body": base64.b64encode(data).decode("ascii"),
        "isBase64Encoded": True,
    }


# ---------------------------------------------------------------------------
# Lambda entry point
# ---------------------------------------------------------------------------
def lambda_handler(event, context):
    global invocation_count
    invocation_count += 1
    started = time.time()

    method = (event.get("requestContext", {}).get("http", {}).get("method")
              or event.get("httpMethod") or "GET").upper()
    path = event.get("rawPath") or event.get("path") or "/"
    # Strip a stage name such as /prod if the API uses a named stage.
    stage = event.get("requestContext", {}).get("stage")
    if stage and stage != "$default" and path.startswith(f"/{stage}"):
        path = path[len(stage) + 1:] or "/"
    path = path.rstrip("/") or "/"

    try:
        if path.startswith("/images/") and method == "GET":
            response = image_file(path)
        elif path in ("/", "/index.php") and method == "GET":
            response = home_page(context)
        elif path in ("/menu", "/menu.php") and method == "GET":
            response = menu_page(context)
        elif path in ("/order", "/processOrder.php") and method == "POST":
            response = process_order(event, context)
        elif path in ("/orders", "/orderHistory.php") and method == "GET":
            response = order_history_page(context)
        else:
            body = f'<p class="error">Page not found: {esc(method)} {esc(path)}</p>'
            response = html_response(page("Not found", body, context), 404)
    except Exception as exc:  # show a friendly page and log the real error to CloudWatch
        print(json.dumps({"event": "error", "path": path, "error": repr(exc)}))
        body = '<p class="error">Sorry, something went wrong. Please try again.</p>'
        response = html_response(page("Error", body, context), 500)

    print(json.dumps({"event": "request", "method": method, "path": path,
                      "status": response["statusCode"],
                      "ms": round((time.time() - started) * 1000, 1)}))
    return response

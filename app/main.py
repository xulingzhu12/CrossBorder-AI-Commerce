import os
import stripe

from contextlib import asynccontextmanager
from pathlib import Path
from fastapi.responses import FileResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from fastapi import FastAPI, HTTPException, status, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.assistant import Prompt, generate
from app.database import SessionLocal, Base, engine
from app.models import Product as ProductModel
from app.models import Order as OrderModel


@asynccontextmanager
async def lifespan(app: FastAPI):
    if engine.dialect.name == "sqlite":
        Base.metadata.create_all(engine)
    yield
    engine.dispose()


stripe.api_key = os.getenv("STRIPE_SECRET_KEY")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET")

app = FastAPI(
    title="CrossBorder AI Commerce API",
    version="0.3.0", lifespan=lifespan
)


# =========================
# Pydantic 数据模型
# =========================

class Product(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    price: float = Field(gt=0, le=999999, multiple_of=0.01)
    description: str | None = Field(default=None, max_length=500)


class OrderCreate(BaseModel):
    product_id: int
    quantity: int = Field(gt=0)


# =========================
# 数据库会话
# =========================

def get_db():
    db = SessionLocal()

    try:
        yield db
    finally:
        db.close()


# =========================
# 根接口
# =========================

@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database unavailable")
    return {"status": "ok", "database": engine.dialect.name}


@app.get("/dashboard", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"))


@app.get("/")
def root():
    return {
        "message": "CrossBorder AI Commerce API is running"
    }


# =========================
# 商品接口
# =========================

# 获取全部商品
@app.get("/products")
def get_products(
    db: Session = Depends(get_db)
):
    products = db.query(ProductModel).all()

    return products


# 创建商品
@app.post(
    "/products",
    status_code=status.HTTP_201_CREATED
)
def create_product(
    product: Product,
    db: Session = Depends(get_db)
):
    new_product = ProductModel(
        name=product.name,
        price=product.price,
        description=product.description
    )

    db.add(new_product)
    db.commit()
    db.refresh(new_product)

    return new_product


# 获取单个商品
@app.get("/products/{product_id}")
def get_product(
    product_id: int,
    db: Session = Depends(get_db)
):
    product = (
        db.query(ProductModel)
        .filter(ProductModel.id == product_id)
        .first()
    )

    if product is None:
        raise HTTPException(
            status_code=404,
            detail="Product not found"
        )

    return product


# =========================
# 订单接口
# =========================

# 获取全部订单
@app.get("/orders")
def get_orders(
    db: Session = Depends(get_db)
):
    orders = db.query(OrderModel).all()

    return orders


# 创建订单
@app.post(
    "/orders",
    status_code=status.HTTP_201_CREATED
)
def create_order(
    order: OrderCreate,
    db: Session = Depends(get_db)
):
    selected_product = (
        db.query(ProductModel)
        .filter(ProductModel.id == order.product_id)
        .first()
    )

    if selected_product is None:
        raise HTTPException(
            status_code=404,
            detail="Product not found"
        )

    total_amount = (
        selected_product.price
        * order.quantity
    )

    new_order = OrderModel(
        product_id=selected_product.id,
        quantity=order.quantity,
        unit_price=selected_product.price,
        total_amount=round(total_amount, 2),
        status="pending"
    )

    db.add(new_order)
    db.commit()
    db.refresh(new_order)

    return new_order


# 获取单个订单
@app.get("/orders/{order_id}")
def get_order(
    order_id: int,
    db: Session = Depends(get_db)
):
    order = (
        db.query(OrderModel)
        .filter(OrderModel.id == order_id)
        .first()
    )

    if order is None:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    return order

@app.post("/payments/checkout/{order_id}")
def create_checkout_session(
    order_id: int,
    db: Session = Depends(get_db)
):
    order = (
        db.query(OrderModel)
        .filter(OrderModel.id == order_id)
        .first()
    )

    if order is None:
        raise HTTPException(
            status_code=404,
            detail="Order not found"
        )

    if order.status != "pending":
        raise HTTPException(
            status_code=400,
            detail="Order is not pending"
        )

    product = (
        db.query(ProductModel)
        .filter(ProductModel.id == order.product_id)
        .first()
    )

    if product is None:
        raise HTTPException(
            status_code=404,
            detail="Product not found"
        )

    if not stripe.api_key or not stripe.api_key.startswith("sk_test_"):
        raise HTTPException(status_code=503, detail="Stripe test mode unavailable")

    try:
        checkout_session = stripe.checkout.Session.create(
            mode="payment",
            line_items=[
                {
                    "price_data": {
                        "currency": "usd",
                        "product_data": {
                            "name": product.name
                        },
                        "unit_amount": int(
                            round(order.unit_price * 100)
                        ),
                    },
                    "quantity": order.quantity,
                }
            ],
            success_url=(
                "http://127.0.0.1:8000/payment/success"
                "?session_id={CHECKOUT_SESSION_ID}"
            ),
            cancel_url=(
                "http://127.0.0.1:8000/payment/cancel"
            ),
            metadata={
                "order_id": str(order.id)
            }
        )

        return {
            "order_id": order.id,
            "checkout_session_id": checkout_session.id,
            "checkout_url": checkout_session.url
        }

    except stripe.StripeError as exc:
        raise HTTPException(
            status_code=502,
            detail="Stripe checkout failed"
        )


@app.get("/payment/success")
def payment_success():
    return {
        "message": "Payment completed. Waiting for webhook confirmation."
    }


@app.get("/payment/cancel")
def payment_cancel():
    return {
        "message": "Payment cancelled."
    }

@app.post("/webhooks/stripe")
async def stripe_webhook(
    request: Request,
    db: Session = Depends(get_db)
):
    payload = await request.body()

    signature = request.headers.get("stripe-signature")
    if not STRIPE_WEBHOOK_SECRET or not signature:
        raise HTTPException(status_code=400, detail="Missing webhook configuration or signature")

    try:
        event = stripe.Webhook.construct_event(
            payload,
            signature,
            STRIPE_WEBHOOK_SECRET
        )

    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid payload"
        )

    except stripe.SignatureVerificationError:
        raise HTTPException(
            status_code=400,
            detail="Invalid Stripe signature"
        )

    if event["type"] in ("checkout.session.completed", "checkout.session.async_payment_succeeded"):
        session = event["data"]["object"]
        order_id = (session.get("metadata") or {}).get("order_id", "")
        if session.get("payment_status") == "paid" and str(order_id).isdecimal():
            order = db.get(OrderModel, int(order_id))
            if (order and order.status == "pending"
                    and session.get("currency") == "usd"
                    and session.get("amount_total") == round(order.total_amount * 100)):
                order.status = "paid"
                db.commit()

    return {"received": True}


@app.get("/assistant/mode")
def assistant_mode():
    return {"model": os.getenv("OLLAMA_MODEL", "").strip() or None}


@app.post("/assistant")
def assist(prompt: Prompt):
    facts = None
    if prompt.task != "translate":
        if prompt.product_id is None:
            raise HTTPException(422, "请先选择商品")
        with SessionLocal() as db:
            item = db.get(ProductModel, prompt.product_id)
            if item is None:
                raise HTTPException(404, "商品不存在")
            facts = {"name": item.name, "price": f"USD {item.price:.2f}",
                     "description": item.description}
    return generate(prompt, facts)

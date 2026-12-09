from fastapi import FastAPI
from shared.python_common.observability import metrics_router
from .settings import Settings

settings = Settings()
app = FastAPI(title=settings.app_name)

# Self-registration in the admin service list (auth-service); no-op without SERVICE_REGISTRATION_TOKEN
from shared.python_common.service_registry import register_service  # noqa: E402
register_service(
    name="orders-service", api_endpoint="/orders", pascal_name="OrdersService",
    description="Order management service (stub)",
    make_command="make up",
)

@app.get("/health")
@app.get("/orders/health")
def health():
    return {"status": "ok", "service": settings.app_name}

@app.get("/orders")
def list_orders():
    return [
        {"id": 1001, "customer": "ACME Ltd.", "status": "open"},
        {"id": 1002, "customer": "Compani Ltd.", "status": "released"},
    ]

app.include_router(metrics_router(settings.app_name))

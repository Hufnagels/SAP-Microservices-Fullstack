from fastapi import FastAPI
from shared.python_common.observability import metrics_router
from .settings import Settings

settings = Settings()
app = FastAPI(title=settings.app_name)

# Self-registration in the admin service list (auth-service); no-op without SERVICE_REGISTRATION_TOKEN
from shared.python_common.service_registry import register_service  # noqa: E402
register_service(
    name="inventory-service", api_endpoint="/inventory", pascal_name="InventoryService",
    description="Inventory management service (stub)",
    make_command="make up",
)

@app.get("/health")
@app.get("/inventory/health")
def health():
    return {"status": "ok", "service": settings.app_name}

@app.get("/inventory")
def inventory():
    return [
        {"item_code": "TOWEL-V", "on_hand": 1200},
        {"item_code": "ROLL-MIDI", "on_hand": 850},
    ]

app.include_router(metrics_router(settings.app_name))

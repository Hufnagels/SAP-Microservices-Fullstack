from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .database import init_db
from .routes.maps import router as maps_router

app = FastAPI(title="maps-service", redirect_slashes=False)

# Self-registration in the admin service list (auth-service); no-op without SERVICE_REGISTRATION_TOKEN
from shared.python_common.service_registry import register_service  # noqa: E402
register_service(
    name="maps-service", api_endpoint="/maps", pascal_name="MapsService",
    description="Geospatial / Leaflet map data service (stub)",
    make_command="make up",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    init_db()


app.include_router(maps_router)

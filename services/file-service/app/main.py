from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from .database import init_db
from .routes.files import router as files_router

app = FastAPI(title="file-service", redirect_slashes=False)

# Self-registration in the admin service list (auth-service); no-op without SERVICE_REGISTRATION_TOKEN
from shared.python_common.service_registry import register_service  # noqa: E402
register_service(
    name="file-service", api_endpoint="/files", pascal_name="FileService",
    description="File upload/download with PostgreSQL metadata store",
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


app.include_router(files_router)

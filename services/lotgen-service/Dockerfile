FROM python:3.11-slim
WORKDIR /app
COPY services/lotgen-service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
# Shared python common (service_registry, imported as "shared.python_common")
COPY shared /app/shared
COPY services/lotgen-service/app /app/app
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

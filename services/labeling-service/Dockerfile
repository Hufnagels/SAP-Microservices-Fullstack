FROM python:3.12-slim

WORKDIR /app

COPY services/labeling-service/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# Shared python common (service_registry, imported as "shared.python_common")
COPY shared /app/shared
COPY services/labeling-service/app /app/app

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

FROM python:3.11-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser
EXPOSE 8888
CMD ["sh", "-c", "python -m backend.seed && exec gunicorn -b 0.0.0.0:8888 --workers 2 --threads 4 --timeout 130 app:app"]

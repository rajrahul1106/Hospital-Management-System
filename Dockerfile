FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 5002

# Served by gunicorn (not the Flask dev server) inside the container.
CMD ["gunicorn", "--bind", "0.0.0.0:5002", "--workers", "2", "app:app"]

FROM python:3.11-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY bot/requirements.txt /app/bot/requirements.txt
RUN pip install --no-cache-dir -r /app/bot/requirements.txt

# Bot imports backend models/config in this monorepo layout
COPY bot /app/bot
COPY backend /app/backend

WORKDIR /app/bot
CMD ["python", "main.py"]

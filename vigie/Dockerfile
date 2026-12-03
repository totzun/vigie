FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Europe/Paris VIGIE_DATA_DIR=/data
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY vigie ./vigie
COPY config ./config
VOLUME /data
EXPOSE 8000
CMD ["python", "-m", "vigie", "serve", "--port", "8000"]

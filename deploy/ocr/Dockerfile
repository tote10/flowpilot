FROM python:3.12-alpine
RUN apk upgrade --no-cache && apk add --no-cache poppler-utils tesseract-ocr tesseract-ocr-data-eng tesseract-ocr-data-fra
WORKDIR /app
COPY deploy/ocr/server.py .
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 OMP_THREAD_LIMIT=1
USER 1000:1000
CMD ["python", "server.py"]

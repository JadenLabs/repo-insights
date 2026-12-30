FROM python:3.13-alpine
RUN apk add --no-cache git openssl tzdata
WORKDIR /app
COPY app/ .
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
EXPOSE 8080
HEALTHCHECK --interval=60s --timeout=5s --start-period=15s \
  CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
CMD ["python", "server.py"]

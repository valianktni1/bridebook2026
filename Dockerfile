FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/data
WORKDIR /app
COPY requirements.lock.txt .
RUN pip install --no-cache-dir -r requirements.lock.txt && groupadd -g 568 bridebook && useradd -u 568 -g 568 -M -s /usr/sbin/nologin bridebook
COPY --chown=568:568 app ./app
USER 568:568
EXPOSE 8000
CMD ["sh", "-c", "umask 077; exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --no-proxy-headers --no-access-log"]

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 TZ=Europe/Paris PORT=8080 DATA_FILE=/data/data.json REFRESH_MINUTES=60
WORKDIR /app
COPY fetch_highlights.py football.py server.py ./
COPY static ./static
VOLUME /data
EXPOSE 8080
CMD ["python", "server.py"]

# Seed S = 9152
FROM python:3.13-slim
WORKDIR /app
COPY gateway /app/gateway
ENV GATEWAY_DB=/data/queue.sqlite
VOLUME /data
ENTRYPOINT ["python", "-m", "gateway"]
CMD ["status"]

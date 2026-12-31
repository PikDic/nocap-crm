FROM python:3.13-slim
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app app
COPY web web
COPY model model
RUN useradd -m nocap && mkdir /data && chown nocap /data
USER nocap
ENV DB_PATH=/data/nocap.db DATA_DIR=/data
VOLUME /data
EXPOSE 8000
CMD ["uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]

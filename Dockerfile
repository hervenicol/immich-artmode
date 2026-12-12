FROM python:3.13-slim

# Default caption font (FONT setting), and time zones (TZ): "today" follows local time
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-lato tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY immich-artmode.py .

RUN useradd --uid 1000 --create-home artmode && mkdir /data && chown artmode /data
USER artmode
VOLUME /data
ENV STATE_FILE=/data/state.json PYTHONUNBUFFERED=1

ENTRYPOINT ["python", "/app/immich-artmode.py"]
CMD ["--every", "300"]

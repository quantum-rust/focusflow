FROM python:3.12-alpine

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY config.py state.py schedules.py sounds.py pairing.py validation.py history.py backup.py tokens.py app.py ./
COPY static/ static/

# The schedule lives in its own folder, writable by the unprivileged user,
# so the admin page can save it (atomic write = temp file + rename in that
# folder). Mount a volume here to keep it across rebuilds.
RUN mkdir -p /app/data && chown 65534:65534 /app/data
ENV SCHEDULE_FILE=/app/data/schedule.json

USER 65534:65534

EXPOSE 8080 8443

CMD ["python", "app.py"]

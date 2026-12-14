FROM python:3.11-slim-bookworm

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Der Code kommt aus dem eingebundenen Ordner (docker-compose: .:/app), nicht aus dem Image.
CMD [ "python3", "-u", "app.py" ]

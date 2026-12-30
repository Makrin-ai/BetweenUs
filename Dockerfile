FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home app && mkdir data && chown app:app data
COPY bot.py design.py storage.py flow.py ./
USER app
CMD ["python","bot.py"]

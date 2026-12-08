FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 DATA_DIR=/srv/data
WORKDIR /srv
COPY src/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY src/app ./app
COPY data ./data
COPY src/tests ./tests
RUN python -m unittest discover -s tests -v
EXPOSE 80
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "80", "--proxy-headers"]

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
# prima le dipendenze (cambiano di rado), poi il codice: sfrutta la build cache
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app/ app/
# exec form: uvicorn e' PID 1 e riceve SIGTERM da docker stop
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

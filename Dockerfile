FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir local && chown 1000:1000 local
COPY src/ src/
COPY data/ data/
COPY static/ static/
COPY tests/test_cases.json tests/
COPY workshop.py batch.py lab.py server.py ./
RUN chmod -R a+rX /app/static /app/data /app/src /app/tests
USER 1000:1000
CMD ["python","-m","uvicorn","server:app","--host","0.0.0.0","--port","8765","--no-proxy-headers"]

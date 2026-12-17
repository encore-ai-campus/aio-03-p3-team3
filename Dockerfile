FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend backend
COPY frontend frontend
COPY .streamlit .streamlit
RUN useradd --uid 10001 --create-home nsp && install -d -o nsp -g nsp /data
USER nsp
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]

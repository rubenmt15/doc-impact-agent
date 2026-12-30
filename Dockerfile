FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY src ./src
RUN pip install --no-cache-dir ".[api,postgres]"
COPY data ./data
COPY recordings ./recordings
RUN useradd --create-home app && mkdir -p .doc-impact out && chown -R app /app
USER app
EXPOSE 8000
CMD ["uvicorn", "--factory", "doc_impact.api:from_environment", "--host", "0.0.0.0", "--port", "8000"]

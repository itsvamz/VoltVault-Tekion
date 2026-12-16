FROM python:3.12-slim
WORKDIR /srv
COPY apps/model_service/requirements.txt /srv/requirements.txt
RUN pip install --no-cache-dir -r /srv/requirements.txt
COPY apps/model_service /srv/apps/model_service
RUN touch /srv/apps/__init__.py && useradd -r -u 10001 svc
USER svc
ENV MODEL_DIR=/models
EXPOSE 8100
CMD ["uvicorn", "apps.model_service.main:app", "--host", "0.0.0.0", "--port", "8100"]

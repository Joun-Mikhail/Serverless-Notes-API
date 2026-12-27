# The image of both instances of the comparison: the server variant and the load generator.
# Build from the repository root: docker build -t notes-cmp -f scripts/comparison/Dockerfile .
FROM public.ecr.aws/docker/library/python:3.13-slim
RUN pip install --no-cache-dir boto3==1.45.8 gunicorn==27.0.1 "pyjwt[crypto]==2.15.1"
WORKDIR /app
COPY backend/src backend/src
COPY scripts scripts
ENV PYTHONPATH=/app/backend/src:/app/scripts/comparison:/app/scripts/testing PYTHONDONTWRITEBYTECODE=1

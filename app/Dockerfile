# INSECURE Dockerfile (caught by Trivy config / Checkov / Hadolint)
FROM python:3.7

WORKDIR /app
COPY . .
RUN pip install -r requirements.txt

# Secret baked into the image layer - anyone who pulls the image can read it
ENV DB_PASSWORD=SuperSecret123!

# Runs as root (no USER instruction), no HEALTHCHECK
EXPOSE 5000
CMD ["python", "app.py"]

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OPENBLAS_NUM_THREADS=1 \
    OMP_NUM_THREADS=1 \
    MPLBACKEND=Agg \
    MPLCONFIGDIR=/opt/matplotlib-cache \
    HOME=/tmp

COPY requirements-tools.txt /tmp/requirements-tools.txt
RUN pip install --no-cache-dir -r /tmp/requirements-tools.txt \
    && mkdir -p /opt/matplotlib-cache \
    && python -c "from matplotlib import font_manager; font_manager._load_fontmanager()" \
    && chmod -R a+rX /opt/matplotlib-cache

WORKDIR /opt/org-consult
COPY tools ./tools
USER 10001:10001
ENTRYPOINT ["python", "-m", "tools.worker"]

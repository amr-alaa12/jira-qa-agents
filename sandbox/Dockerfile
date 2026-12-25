FROM mcr.microsoft.com/playwright/python:v1.51.0-noble
RUN pip install --no-cache-dir pytest==8.3.5 playwright==1.51.0 pytest-playwright==0.7.0
COPY launch.py /opt/launch.py
ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
WORKDIR /tmp
ENTRYPOINT ["python", "-I", "/opt/launch.py"]
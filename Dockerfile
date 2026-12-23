# 1. Start from a small Linux image that already contains Python.
FROM python:3.13-slim

# 2. Show logs immediately and do not write .pyc files.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

# 3. Everything below happens in /srv inside the container.
WORKDIR /srv

# 4. Install dependencies first. Docker caches this step, so changing the code
#    later does not reinstall everything.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 5. Copy the application itself.
COPY app ./app

# 6. Run as an ordinary user, not as root, and give it a folder for the databases.
RUN useradd --create-home tramcast && mkdir data && chown tramcast data
USER tramcast
VOLUME /srv/data

# 7. Hosting platforms choose the port themselves and pass it in PORT.
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]

# The keelspec.com playground. Built from site/playground/ after the deploy job
# copies the package and the example into src/ (see .github/workflows/deploy-site.yml):
#
#   src/keelspec/  src/pyproject.toml  src/README.md  src/LICENSE  src/example/
#   src/factory-demo/factory_demo.py
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# git, for the factory tab: the line works in worktrees and makes branches.
RUN apt-get update && apt-get install -y --no-install-recommends git \
    && rm -rf /var/lib/apt/lists/*

# KeelSpec from this repository, with the runtime extra (httpx, mcp), not from PyPI:
# the playground shows what is on main. FastAPI and uvicorn are resolved in the same
# install, because mcp decides which Starlette (and so which FastAPI) can be used.
COPY src/keelspec /build/keelspec
COPY src/pyproject.toml src/README.md src/LICENSE /build/
COPY requirements.txt /build/
RUN pip install --no-cache-dir "/build[runtime]" -r /build/requirements.txt && rm -rf /build

# The example every session starts from. Owned by root and read-only to the app:
# sessions are copies under /data.
COPY src/example /app/example
COPY src/factory-demo /app/factory-demo
COPY play.py worker.py ./

RUN useradd --uid 10002 --create-home play && mkdir -p /data && chown play:play /data
USER play

EXPOSE 8100
CMD ["uvicorn", "play:app", "--host", "0.0.0.0", "--port", "8100", "--workers", "1"]

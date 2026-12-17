"""Entry of the bulk ingest service, with its own requirements so that DuckDB and boto3 never join
the main API's bundle (api/requirements.txt).

It is NOT part of the website's Vercel project. Two Python functions with different requirements
cannot live there: Vercel installs both into one environment, the second install removes the
first one's packages, and the whole deployment fails (tried on 17 Dec 2026). It needs a Vercel
project or a worker of its own. Until then the bulk connector runs on a laptop."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "apps", "api"))

from fastapi import FastAPI

from app.network.ingest_api import router

app = FastAPI(title="VoltVault bulk ingest", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)

"""Vercel entry of the bulk ingest function. It has its own folder so that DuckDB and boto3
(api/ingest/requirements.txt) never join the main API's bundle (api/requirements.txt)."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "apps", "api"))

from fastapi import FastAPI

from app.network.ingest_api import router

app = FastAPI(title="VoltVault bulk ingest", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)

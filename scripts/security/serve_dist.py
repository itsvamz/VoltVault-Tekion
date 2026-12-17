"""Serve the production build the way Vercel does: dist/ with the headers from vercel.json, every
unknown path to index.html, and /api/* passed to the app. For the ZAP scan and browser checks.

  .venv/bin/python scripts/security/serve_dist.py 4173 http://127.0.0.1:8000 [vercel.json] [dist]
"""

import json
import sys
from http.cookiejar import DefaultCookiePolicy
from pathlib import Path

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.responses import FileResponse, Response
from starlette.routing import Route

ROOT = Path(__file__).resolve().parents[2]
HOP = {"host", "connection", "content-length", "transfer-encoding", "content-encoding"}


def build(api, vercel, dist):
    rules = json.loads(Path(vercel).read_text()).get("headers", [])
    headers = {h["key"]: h["value"] for r in rules if r["source"] == "/(.*)" for h in r["headers"]}
    dist = Path(dist).resolve()
    client = httpx.AsyncClient(base_url=api, timeout=120)
    client.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))  # keep nobody's session

    async def proxy(request):
        sent = [(k, v) for k, v in request.headers.items() if k not in HOP] + [("x-forwarded-host", request.headers["host"])]
        url = httpx.URL(path=request.url.path, query=request.url.query.encode())
        r = await client.request(request.method, url, headers=sent, content=await request.body())
        out = Response(r.content, r.status_code)
        out.raw_headers.extend((k, v) for k, v in r.headers.raw if k.lower().decode() not in HOP)
        return finish(out)

    async def page(request):
        f = (dist / request.path_params["path"]).resolve()
        return finish(FileResponse(f if f.is_file() and f.is_relative_to(dist) else dist / "index.html"))

    def finish(response):
        response.headers.update(headers)
        return response

    return Starlette(routes=[
        Route("/api/{path:path}", proxy, methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]),
        Route("/{path:path}", page),
    ])


if __name__ == "__main__":
    port, api, *rest = sys.argv[1:]
    vercel, dist = (rest + [ROOT / "vercel.json", ROOT / "dist"][len(rest):])[:2]
    uvicorn.run(build(api, vercel, dist), host="127.0.0.1", port=int(port), log_level="warning")

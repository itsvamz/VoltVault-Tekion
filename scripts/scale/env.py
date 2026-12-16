"""Print random local secrets for docker-compose.scale.yml.

    .venv/bin/python -m scripts.scale.env > .env.scale     # gitignored; never commit it
"""

import secrets

for name in ("SCALE_PG_PASSWORD", "SCALE_S3_SECRET", "SCALE_MODEL_TOKEN"):
    print(f"{name}={secrets.token_urlsafe(24)}")
print(f"SCALE_S3_KEY=vv{secrets.token_hex(6)}")

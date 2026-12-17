"""Daily retention job (apps/api/app/platform/retention.py). Does nothing unless RETENTION=on.

    .venv/bin/python -m scripts.platform.retention
"""

import json

from apps.api.app.platform import retention

if __name__ == "__main__":
    result = retention.run()
    print(json.dumps(result) if result else "Retention is off (RETENTION=on turns it on)")

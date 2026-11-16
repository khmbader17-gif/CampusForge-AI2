import os
import sys
import tempfile
from pathlib import Path

_tmp = tempfile.mkdtemp()
os.environ.update({"DATABASE_URL": os.environ.get("TEST_DATABASE_URL") or "sqlite:///" + os.path.join(_tmp, "test.db"), "COOKIE_SECURE": "false", "ANTHROPIC_API_KEY": "",
                   "ADMIN_EMAIL": "", "ADMIN_PASSWORD": "", "ALLOWED_EMAIL_DOMAINS": "", "AUTO_APPROVE_SIGNUPS": "true"})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

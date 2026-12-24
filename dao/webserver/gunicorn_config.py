import sys
from pathlib import Path

sys.path.append("../../")
from dao.prog.config.loader import load_v3_configuration
from dao.prog.config.models.dashboard import DashboardConfig

app_datapath = "app/static/data/"
try:
    _config = load_v3_configuration(Path(app_datapath + "options.yaml"))
    port = _config.dao.dashboard_port
except Exception:
    port = DashboardConfig().port
workers = 2
bind = f"0.0.0.0:{port}"
forwarded_allow_ips = "*"
secure_scheme_headers = {"X-Forwarded-Proto": "https"}
timeout = 120

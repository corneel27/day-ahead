import datetime
import fnmatch
import json
import os
import re
import threading
import time
from contextlib import nullcontext
from io import StringIO
from pathlib import Path
from subprocess import DEVNULL, Popen

import requests
import yaml
from flask import (
    Blueprint,
    abort,
    has_request_context,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from hassapi.exceptions import ClientError, Unauthorised
from pydantic import ValidationError
from requests.exceptions import Timeout
from sqlalchemy import Table
from werkzeug.security import safe_join

from dao.prog.config.loader import (
    ConfigurationLoader,
    ConfigValidationError,
    atomic_configuration_writer,
    configuration_lock,
    configuration_path,
    read_configuration,
    read_v3_configuration,
    secrets_file_path,
    write_configuration,
    write_secrets_file,
)
from dao.prog.config.migrations.v2_to_v3 import normalize_v3_config
from dao.prog.config.models.homeassistant import (
    HomeAssistantAccessTokenError,
    HomeAssistantConfigV3,
)
from dao.prog.config.versions.v3 import ConfigurationV3
from dao.prog.da_report import Report
from dao.prog.version import __version__

from .config_form import apply_form_values, build_form_sections
from .config_yaml import render_config_yaml

v2 = Blueprint("v2", __name__)


@v2.errorhandler(Unauthorised)
def home_assistant_unauthorised(_error):
    return render_template(
        "v2/home-assistant-error.html",
        error_message=("Home Assistant rejected the API credentials. Check the Home Assistant "
                       "access token in the configuration, then try again."),
    ), 503


@v2.errorhandler(ClientError)
def home_assistant_client_error(_error):
    return render_template(
        "v2/home-assistant-error.html",
        error_message=("The Home Assistant API request failed. Check the Home Assistant "
                       "address and availability, then try again."),
    ), 503


def create_report():
    try:
        return Report(app_datapath + "/options.yaml")
    except Timeout as error:
        raise ClientError("Home Assistant API connection timed out") from error


@v2.context_processor
def inject_data():
    return {
        "version": __version__,
        "vite_tags": vite_tags("assets/main.js")
    }

# globals
app_datapath = os.environ.get("DAO_WEB_DATA_DIR", "app/static/data").rstrip("/") + "/"

VITE_DEV_PORT = os.getenv("VITE_DEV_PORT", "5173")
VITE_MANIFEST = Path("app/static/build/.vite/manifest.json")

def vite_dev_server() -> str:
    """
    Base URL of the Vite dev server as seen by the browser.

    Set VITE_DEV_SERVER to pin it explicitly (for example, when the dev server sits
    behind a proxy or a tunnel on a different port).  Otherwise, it is derived from
    the host the page itself was requested on, so the assets are loaded from the
    same machine that serves the application instead of from a hardcoded
    "localhost", which would resolve to the browser's own machine.
    """
    pinned = os.getenv("VITE_DEV_SERVER")
    if pinned:
        return pinned.rstrip("/")
    if has_request_context():
        # request.host includes the port; strip it, keep the (possibly IPv6) host.
        host = request.host
        if host.startswith("["):  # [::1]:5000
            host = host[: host.index("]") + 1]
        elif ":" in host:
            host = host.rsplit(":", 1)[0]
        # Protocol relative, so the scheme follows the page itself.
        return f"//{host}:{VITE_DEV_PORT}"
    return f"http://localhost:{VITE_DEV_PORT}"

def vite_tags(entry: str) -> str:
    if os.getenv("VITE_DEV") == "1":
        dev_server = vite_dev_server()
        return f'<script type="module" src="{dev_server}/@vite/client"></script>' \
               f'<script type="module" src="{dev_server}/{entry}"></script>'

    if not VITE_MANIFEST.exists():
        raise RuntimeError("Vite manifest not found. Run 'npm run build' in the Vite server directory.")

    with VITE_MANIFEST.open() as f:
        manifest = json.load(f)

    asset = manifest[entry]

    tags = []

    for css in asset.get("css", []):
        href = url_for("static", filename=f"build/{css}")
        tags.append(f'<link rel="stylesheet" href="{href}">')

    src = url_for("static", filename=f'build/{asset["file"]}')
    tags.append(f'<script type="module" src="{src}"></script>')

    return "\n".join(tags)


def get_file_list_with_ts(path: str, pattern: str) -> list:
    """
    get a time-ordered file list with name and timestamp from filename
    :parameter path: folder
    :parameter pattern: wildcards to search for
    """
    flist = []
    for f in os.listdir(path):
        if fnmatch.fnmatch(f, pattern):
            # Extract timestamp from filename (e.g. calc_2026-02-17__08-45.png) because datetime picker works with
            # absolute timestamps and the file modification date might differ from the timestamp in the filename, which is the intended reference time for the user
            m = re.search(r"(\d{4}-\d{2}-\d{2})__(\d{2})[:-](\d{2})(?:[:-](\d{2}))?", f)
            if m:
                try:
                    seconds = m.group(4) or "00"
                    dt_str = f"{m.group(1)} {m.group(2)}:{m.group(3)}:{seconds}"
                    dt = datetime.datetime.strptime(dt_str, "%Y-%m-%d %H:%M:%S")
                    timestamp = dt.timestamp()  # Local time as epoch
                    flist.append({
                        "name": f,
                        "time": timestamp,
                    })
                except (ValueError, OSError):
                    # Fallback to mtime if filename parsing fails
                    fullname = os.path.join(path, f)
                    flist.append({
                        "name": f,
                        "time": int(os.path.getmtime(fullname)),
                    })

    flist.sort(key=lambda x: (x["time"], x["name"].lower()))
    return flist


def get_closest_index_from_list(flist: list, ts: float) -> int:
    return min(
        range(len(flist)),
        key=lambda i: abs(flist[i].get("time", 0) - ts)
    )


STATEFILE = "../data/task_state.json"
STALE_AFTER = 600

def save_task_state(state):
    # Write to tmp file and replace (atomic)
    # This prevents race condition between read and write
    state = {
        **state,
        "last_update": time.time(),
    }

    temp_file = STATEFILE + ".tmp"

    with open(temp_file, "w", encoding="utf-8") as f:
        json.dump(state, f)
        f.flush()
        os.fsync(f.fileno())

    os.replace(temp_file, STATEFILE)


def get_task_state() -> dict:
    no_state = {
        "status": "idle",
        "task": None,
        "logfile": None,
        "started": None,
    }

    try:
        with open(STATEFILE, encoding="utf-8") as f:
            state = json.load(f)
    except FileNotFoundError:
        return no_state
    except (json.JSONDecodeError, OSError):
        return no_state

    last_update = state.get("last_update", 0)

    if (
        state.get("status") == "running"
        and time.time() - last_update > STALE_AFTER
    ):
        return no_state

    return state

def run_and_log(cmd, state):
    flist = get_file_list_with_ts(os.path.join(app_datapath, "log"),"*.log",)

    last_log_file = None
    if len(flist) > 0:
        last_log_file = app_datapath + "log/" + flist[-1]["name"]

    print(cmd)
    proc = Popen(
        cmd,
        stdout=DEVNULL,
        stderr=DEVNULL,
        text=True,
    )

    while proc.poll() is None:
        time.sleep(1)

        updated_state = get_task_state()

        if updated_state.get("status") == "cancelled":
            if state["logfile"] and os.path.exists(state["logfile"]):
                os.remove(state["logfile"])

            proc.kill()
            break

        if state["logfile"] is None:
            flist = get_file_list_with_ts(
                os.path.join(app_datapath, "log"),
                "*.log",
            )

            if flist:
                logfile = os.path.join(
                    app_datapath,
                    "log",
                    flist[-1]["name"],
                )

                if logfile != last_log_file:
                    state["logfile"] = logfile
                    save_task_state(state)

        elif state["logfile"] != updated_state.get("logfile"):
            if os.path.exists(state["logfile"]):
                os.remove(state["logfile"])

            proc.kill()
            break

        # Neem de actuele status over voordat de heartbeat geschreven wordt.
        state["status"] = updated_state.get("status", state["status"])

        if state["status"] == "running":
            save_task_state(state)

    proc.wait()

    updated_state = get_task_state()

    if updated_state["logfile"] == state["logfile"]:
        print("Task completed")
        print(proc.returncode)
        state["status"] = "done" if proc.returncode == 0 else "error"
        state["returncode"] = proc.returncode
        save_task_state(state)


def log_chart(datapath: str, pattern: str, filename: str | None = None):
    #  By design; the get_file_list() is called over and over again to ensure an accurate reflection of the files
    flist = get_file_list_with_ts(app_datapath + datapath, pattern)
    last_index = len(flist) - 1
    if len(flist) == 0:
        return None

    show_index = request.args.get("i")
    if filename is not None:
        show_index = next((i for i, item in enumerate(flist) if item["name"] == filename), None)
        if show_index is None:
            return None
    elif show_index is None:
        show_index = last_index
    else:
        show_index = int(show_index)

    show_index = max(0, min(show_index, last_index))

    rq_ts = request.args.get("ts")
    if rq_ts is not None and filename is None:
        show_index = get_closest_index_from_list(flist, datetime.datetime.fromisoformat(rq_ts).timestamp())

    first_index = 0
    prev_index = max(0, show_index - 1)
    next_index = min(last_index, show_index + 1)
    ffprev_index = max(0,
                       get_closest_index_from_list(flist, flist[show_index]["time"] - (6 * 3600)))  # Subtract 6 hours
    ffnext_index = min(last_index,
                       get_closest_index_from_list(flist, flist[show_index]["time"] + (6 * 3600)))  # Add 6 hours
    show_ts = datetime.datetime.fromtimestamp(flist[show_index]["time"]).isoformat()

    return {
        "filename": flist[show_index]["name"],
        "first_index": first_index,
        "ffprev_index": ffprev_index,
        "prev_index": prev_index,
        "show_index": show_index,
        "next_index": next_index,
        "ffnext_index": ffnext_index,
        "last_index": last_index,
        "show_ts": show_ts,
    }


@v2.route("/navigation/<kind>")
def navigation(kind):
    sources = {"chart": ("images/", "*.png"), "log": ("log/", "*.log")}
    if kind not in sources or not request.args.get("filename"):
        abort(404)
    kwargs = log_chart(*sources[kind], filename=request.args["filename"])
    if kwargs is None:
        return "", 204
    return render_template("v2/chart-log-navigation.html", kind=kind, **kwargs)


def get_solar_items_with_ml():
    loader = ConfigurationLoader(Path(app_datapath + "options.yaml"))
    config = loader.load_and_validate()
    if config is None:
        return {}

    solar_options = [
        *config.solar,
        *(
            solar_option
            for battery_option in config.battery
            for solar_option in battery_option.solar
        ),
    ]

    return {
        solar_option.name or "default": solar_option
        for solar_option in solar_options
        if solar_option.ml_prediction
    }


@v2.route("/")
@v2.route("/chart")
def chart():
    kwargs = log_chart("images/", "*.png")
    if kwargs is None:
        return render_template("v2/no-task.html", )

    kwargs["image"] = url_for('static', filename="data/images/" + kwargs["filename"])
    return render_template(
        "v2/chart.html",
        **kwargs
    )


@v2.route("/log")
def log():
    kwargs = log_chart("log/", "*.log")
    if kwargs is None:
        return render_template("v2/no-task.html", )

    log_file = app_datapath + "log/" + kwargs["filename"]
    with open(log_file) as f:
        kwargs["logdata"] = f.read()

    return render_template(
        "v2/log.html",
        **kwargs
    )


@v2.route("/delete-file", methods=["POST"])
def delete_file():
    post_data = request.form.to_dict(flat=True)

    if post_data["confirm"] == "1" and re.match(r'^(images|log)/[^/]+\.(log|png)$', post_data["file"]):
        os.remove(app_datapath + post_data["file"])

    return redirect(url_for('v2.' + post_data["action"], i=post_data["show_index"]))


@v2.route("/tasks")
def tasks():
    from dao.prog.da_const import tasks

    ui_tasks = {
        name: task
        for name, task in tasks.items()
        if task.get("ui_enabled") is not False
    }

    return render_template("v2/tasks.html", tasks=ui_tasks)

@v2.route("/task-cancel")
def task_cancel():
    try:
        state = get_task_state()
        state["status"] = "cancelled"
        save_task_state(state)
        return redirect(url_for('v2.task_state'))
    except Exception:
        return "Error cancelling task", 500


@v2.route("/task-exec", methods=["POST"])
def task_exec():
    from dao.prog.da_const import tasks
    current_state = get_task_state()

    if current_state["status"] == "running":
        return "Process already running: " + current_state["task"], 500

    task_name = request.form.to_dict()["task"]

    if task_name not in tasks:
        return "Invalid task", 500

    # Save the state synchronous to prevent race condition
    state = {
        "status": "running",
        "started": time.time(),
        "task": task_name,
        "returncode": None,
        "logfile": None,
    }
    save_task_state(state)

    cmd = tasks[task_name]["cmd"].copy()
    cmd[1] = "../prog/day_ahead.py"

    if task_name == "get_day_ahead_prices":
        cmd.append(datetime.date.today().strftime("%Y-%m-%d"))

    threading.Thread(
        target=run_and_log,
        args=(cmd, state),
        daemon=True
    ).start()

    return redirect(url_for('v2.task_state'))


@v2.route("/task-state", methods=["GET"])
def task_state():
    current_state = get_task_state()

    content = "No logfile available"
    started = None
    seconds_running = None
    status = current_state["status"]

    if status != "idle":
        started_timestamp = current_state.get("started")
        started = (
            datetime.datetime.fromtimestamp(started_timestamp)
            if started_timestamp is not None
            else None
        )

        last_update = (
            time.time()
            if status == "running"
            else current_state.get("last_update")
        )

        seconds_running = None
        if last_update is not None and started is not None:
            last_update = datetime.datetime.fromtimestamp(last_update)
            seconds_running = int((last_update - started).total_seconds())

        if current_state.get("logfile") is None:
            content = "No log data available yet"
        else:
            try:
                with open(current_state["logfile"]) as f:
                    content = f.read()
            except (OSError, UnicodeError):
                content = "Could not read logfile"

    headers = {
        "HX-Push-Url": "false",
    }

    return render_template(
        "v2/task-status.html",
        task_state=current_state,
        started=started,
        seconds_running=seconds_running,
        content=content,
    ), headers


def reports_gen(subject: str, view: str, period: str, solar_item=None, date: datetime.datetime = None):
    report = create_report()
    prognose = period in ["vandaag en morgen", "morgen", "today_with_forecast"]
    if period == "today_with_forecast":
        period = "vandaag"

    if date is None:
        date = datetime.date.today()
    tot = None

    if not prognose:
        now = datetime.datetime.now()
        tot = report.periodes[period]["tot"]
        tot = min(tot, datetime.datetime(now.year, now.month, now.day, now.hour))

    interval = report.periodes[period]["interval"]

    if subject == "grid":
        report_df = report.get_grid_data(period, _tot=tot)
        report_df = report.calc_grid_columns(
            report_df, interval, view
        )
    elif subject == "balans":
        report_df, _lastmoment = report.get_energy_balance_data(
            period, _tot=tot
        )
        report_df = report.calc_balance_columns(
            report_df, interval, view
        )
    elif subject == "co2":
        report_df = report.calc_co2_emission(period, _tot=tot, active_interval=interval, active_view=view)
    elif subject == "save_co2":
        report_df = report.calc_saving_co2(period, _tot=tot, active_interval=interval, active_view=view)
    elif subject == "save_cons":
        report_df = report.calc_saving_consumption(
            active_period=period,
            _tot=tot,
            active_interval=interval,
            active_view=view,
        )
    elif subject == "save_cost":
        report_df = report.calc_saving_cost(
            active_period=period,
            _tot=tot,
            active_interval=interval,
            active_view=view,
        )
    elif subject == "solar":
        report_df = report.calc_solar_data(
            device=solar_item,
            day=date,
            active_view=view,
        )
    else:
        raise Exception("Invalid subject")

    report_df.round(3)

    if view == "tabel":
        report_data = [
            report_df.to_html(
                index=False,
                justify="right",
                decimal=",",
                classes="data",
                border=0,
                float_format="{:.3f}".format,
            )
        ]
    else:
        if subject == "grid":
            report_data = report.make_graph(report_df, period)
        elif subject == "balans":
            report_data = report.make_graph(
                report_df, period, report.balance_graph_options
            )
        elif subject == "co2":
            report_data = report.make_graph(report_df, period, report.co2_graph_options)
        elif subject == "save_co2":
            report_data = report.make_graph(report_df, period, report.saving_co2_graph_options)
        elif subject == "save_cons":
            report_data = report.make_graph(
                report_df, period, report.saving_cons_graph_options
            )
        elif subject == "save_cost":
            report_data = report.make_graph(
                report_df, period, report.saving_cost_graph_options
            )
        elif subject == "solar":
            report_data = report.make_graph(
                report_df,
                "vandaag",
                _options=report.solar_graph_options,
                _title=f"Solar production {date.strftime('%Y-%m-%d')}"
            )
        else:
            raise Exception("Invalid subject")

    return report_data


def co2_sensor_config():
    config = ConfigurationLoader(Path(app_datapath) / "options.yaml").load_and_validate()
    return config.report.co2_intensity_sensor if config and config.report else None


@v2.route("/reports", methods=["GET"])
def reports():
    subject = request.args.get("subject", default="grid")
    view = request.args.get("view", default="tabel")
    period = request.args.get("period", default="vandaag")
    sensor = co2_sensor_config()
    if subject == "co2" and not sensor:
        abort(404)
    if subject == "co2" and period in ("today_with_forecast", "morgen", "vandaag en morgen"):
        period = "vandaag"
    report_data = reports_gen(subject, view, period)
    return render_template(
        "v2/report.html",
        title="Reports",
        period=period,
        subject=subject,
        view=view,
        report_data=report_data,
        co2_warning=isinstance(sensor, list) and len(sensor) > 1,
        subject_options=[{"label": "Grid", "value": "grid"},
                         {"label": "Balance", "value": "balans"}] + ([{"label": "CO2", "value": "co2"}] if sensor else [])
    )


@v2.route("/savings", methods=["GET"])
def savings():
    subject = request.args.get("subject", default="save_cons")
    view = request.args.get("view", default="tabel")
    period = request.args.get("period", default="vandaag")
    sensor = co2_sensor_config()
    if subject == "save_co2" and not sensor:
        abort(404)
    if subject == "save_co2" and period in ("today_with_forecast", "morgen", "vandaag en morgen"):
        period = "vandaag"
    report_data = reports_gen(subject, view, period)
    return render_template(
        "v2/report.html",
        title="Savings",
        period=period,
        subject=subject,
        view=view,
        report_data=report_data,
        co2_warning=isinstance(sensor, list) and len(sensor) > 1,
        subject_options=[{"label": "Consumption", "value": "save_cons"},
                         {"label": "Cost", "value": "save_cost"}] + ([{"label": "CO2 emissions", "value": "save_co2"}] if sensor else [])
    )


@v2.route("/solar")
def solar():
    solar_items = get_solar_items_with_ml()

    if len(solar_items) == 0:
        return render_template("v2/solar-not-found.html")

    subject = request.args.get("subject", default=next(iter(solar_items.keys())))
    view = request.args.get("view", default="grafiek")
    period = request.args.get("period", default="vandaag")
    date_str = request.args.get("date")

    if date_str:
        date = datetime.datetime.strptime(date_str, "%Y-%m-%d").date()
    else:
        date = datetime.datetime.today()

    date_str = date.strftime("%Y-%m-%d")

    report_data = reports_gen("solar", view, period, solar_item=solar_items[subject], date=date)
    return render_template(
        "v2/report.html",
        title="Solar",
        period=period,
        subject=subject,
        view=view,
        report_data=report_data,
        hide_period=True,
        show_datepicker=True,
        date=date_str,
        subject_options=[
            {"label": key, "value": key}
            for key in solar_items
        ]
    )


@v2.route("/reports-v2", methods=["GET"])
def reportsv2():
    today = datetime.datetime.combine(
        datetime.date.today(),
        datetime.time.min
    )

    tomorrow = today + datetime.timedelta(days=1)
    start = request.args.get("start", default=today.isoformat())
    end = request.args.get("end", default=tomorrow.isoformat())
    fields = request.args.get("fields", default="prod,cons,cost,profit")
    aggregate = request.args.get("aggregate", default="hour")

    fields = fields.split(",")

    report = create_report()
    vars = report.get_vars()

    return render_template(
        "v2/reports-v2.html",
        start=start,
        end=end,
        aggregate=aggregate,
        vars=vars,
        fields=fields,
    )


@v2.route("/config", methods=["GET", "POST"])
def config():
    options_path = Path(app_datapath) / "options.yaml"
    saving = request.method == "POST"
    error = None
    success = None

    content = ""
    try:
        if saving:
            content = request.form["config"]
        with configuration_lock(options_path) if saving else nullcontext():
            path = configuration_path(options_path)
            if not saving:
                content = path.read_text(encoding="utf-8")
            options = read_v3_configuration(StringIO(content), path)
            ConfigurationV3.model_validate(options)
            if saving:
                target = path.resolve()
                try:
                    source_stat = target.stat()
                except FileNotFoundError:
                    source_stat = None
                with atomic_configuration_writer(target, source_stat) as file:
                    file.write(content)
                success = "Config updated successfully"
    except ValidationError as exc:
        if saving:
            error = str(ConfigValidationError(exc))
        else:
            error = "Not editable through config-ui, fix error(s) first:\r\n " + str(ConfigValidationError(exc))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        error = str(exc)

    return render_template(
        "v2/config.html",
        content=content,
        success=success,
        error=error,
    )


def _home_assistant_api_request(resource: str) -> tuple[str, str]:
    """Build the HA API URL and resolve its token from config and secrets."""
    config_path = configuration_path(Path(app_datapath) / "options.yaml")
    with config_path.open(encoding="utf-8") as file:
        options = read_configuration(file, config_path)
    ha = normalize_v3_config(options).get("homeassistant") or {}
    if not isinstance(ha, dict):
        raise ValueError("Home Assistant settings must be an object.")

    connection = HomeAssistantConfigV3.model_validate(ha)
    secrets = {}
    if connection.hasstoken and connection.hasstoken.is_secret_reference():
        secrets = ConfigurationLoader(config_path).secrets
    base_url, token = connection.resolve_connection(secrets)
    return base_url + "api/" + resource, token


@v2.route("/config-ui/time-zone", methods=["GET"])
def config_ui_time_zone():
    """Expose only the installation time zone, never the full HA config."""
    try:
        url, token = _home_assistant_api_request("config")
        response = requests.get(
            url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=4,
            allow_redirects=False,
        )
        data = response.json() if response.status_code == 200 else None
        zone = data.get("time_zone") if isinstance(data, dict) else None
    except (HomeAssistantAccessTokenError, requests.exceptions.RequestException, OSError, ValueError, yaml.YAMLError):
        zone = None
    return jsonify(time_zone=zone.strip() if isinstance(zone, str) else None), 200, {"Cache-Control": "no-store"}


@v2.route("/config-ui/entities", methods=["GET"])
def config_ui_entities():
    """Return Home Assistant entity suggestions without exposing its access token."""
    try:
        states_url, token = _home_assistant_api_request("states")
    except HomeAssistantAccessTokenError:
        return jsonify(error=("Check the Home Assistant access token and any referenced secret. "
                              "A custom Home Assistant address requires an explicit access token.")), 400
    except (OSError, ValueError, yaml.YAMLError):
        return jsonify(error="Could not load Home Assistant settings. Check the configuration and secrets files."), 400

    try:
        response = requests.get(
            states_url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            timeout=10,
            allow_redirects=False,
        )
        if response.status_code == 401:
            return jsonify(error="Home Assistant rejected the configured access token."), 401
        response.raise_for_status()
        states = response.json()
    except requests.exceptions.Timeout:
        return jsonify(error="Home Assistant did not respond within 10 seconds."), 504
    except ValueError:
        return jsonify(error="Home Assistant returned an invalid states response."), 502
    except requests.exceptions.RequestException:
        return jsonify(error="Could not connect to Home Assistant. Check its host, port, and protocol."), 502

    if not isinstance(states, list):
        return jsonify(error="Home Assistant returned an invalid states response."), 502

    entities = []
    for state in states:
        if not isinstance(state, dict):
            continue
        entity_id = state.get("entity_id")
        if not isinstance(entity_id, str) or "." not in entity_id:
            continue
        attributes = state.get("attributes")
        attributes = attributes if isinstance(attributes, dict) else {}
        entities.append({
            "entity_id": entity_id,
            "friendly_name": attributes.get("friendly_name") or entity_id,
            "state": state.get("state", ""),
            "unit": attributes.get("unit_of_measurement", ""),
        })

    entities.sort(key=lambda entity: (entity["entity_id"].split(".", 1)[0], entity["entity_id"]))
    return jsonify(entities=entities)


@v2.route("/config-ui", methods=["GET", "POST"])
def config_ui():
    options_path = Path(app_datapath) / "options.yaml"
    saving = request.method == "POST"
    error = None
    success = None
    values = None

    try:
        with configuration_lock(options_path) if saving else nullcontext():
            try:
                path = configuration_path(options_path)
                with path.open(encoding="utf-8") as file:
                    content = file.read()
                    original = read_v3_configuration(StringIO(content), path)
                    source_stat = os.fstat(file.fileno())
                ConfigurationV3.model_validate(original)
                values = normalize_v3_config(original)
            except (OSError, ValueError, yaml.YAMLError):
                # The raw editor displays the file and its validation error.
                return redirect(url_for("v2.config"), code=303)

            if saving:
                sections = build_form_sections(ConfigurationV3, values)
                updated = apply_form_values(values, sections, request.form)
                values = updated
                validated = ConfigurationV3.model_validate(updated)
                if "homeassistant" in updated and "address" in updated["homeassistant"]:
                    updated["homeassistant"]["address"] = validated.homeassistant.address
                with atomic_configuration_writer(path, source_stat) as file:
                    if path.suffix.lower() in (".yaml", ".yml"):
                        file.write(render_config_yaml(path, content, original, updated))
                    else:
                        write_configuration(updated, file, path)
                        file.write("\n")
                success = "Config updated successfully"
    except ValidationError as exc:
        error = str(ConfigValidationError(exc))
    except (OSError, ValueError, yaml.YAMLError) as exc:
        error = f"Could not load or save configuration: {exc}"

    sections = build_form_sections(ConfigurationV3, values) if values is not None else []

    return render_template(
        "v2/config-ui.html",
        sections=sections,
        success=success,
        error=error,
    )


@v2.route("/secrets", methods=["GET", "POST"])
def secrets():
    data_dir = Path(app_datapath)
    error = None
    success = None

    if request.method == "POST":
        content = request.form.get("secrets", "")
        try:
            with configuration_lock(data_dir / "options.yaml"):
                path = secrets_file_path(data_dir / "secrets.yaml")
                read_configuration(StringIO(content), path)
                write_secrets_file(path.resolve(), content)
            success = "Secrets updated successfully"
        except (OSError, ValueError, yaml.YAMLError) as exc:
            error = f"Error: {exc}"
    else:
        try:
            path = secrets_file_path(data_dir / "secrets.yaml")
            content = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            content = "{}\n"
        except OSError as exc:
            content = ""
            error = str(exc)

    return render_template(
        "v2/secrets.html",
        content=content,
        success=success,
        error=error,
    ), 200, {"Cache-Control": "no-store"}

@v2.route("/view-file", methods=["GET", "POST"])
def view_file():
    filename = request.args.get("file")
    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or "\x00" in filename
        or not filename.endswith(".log")
    ):
        abort(400)
    log_dir = (Path(app_datapath) / "log").resolve()
    safe_path = safe_join(str(log_dir), filename)
    if safe_path is None:
        abort(400)
    try:
        log_file = Path(safe_path).resolve()
        if log_file.parent != log_dir:
            abort(400)
        content = log_file.read_text()
    except (FileNotFoundError, IsADirectoryError):
        abort(404)
    except (OSError, RuntimeError):
        abort(400)

    return render_template(
        "v2/view-file.html",
        content=content,
        filename=log_file,
    )

def _alter_hex(hex_color, factor):
    """
    factor < 1 = darker
    """
    hex_color = hex_color.lstrip("#")

    r = int(hex_color[0:2], 16)
    g = int(hex_color[2:4], 16)
    b = int(hex_color[4:6], 16)

    r = max(0, min(255, int(r * factor)))
    g = max(0, min(255, int(g * factor)))
    b = max(0, min(255, int(b * factor)))

    return f"#{r:02x}{g:02x}{b:02x}"

def _datasets_config():
    report = Report(app_datapath + "/options.yaml")
    metadata = report.db_da.metadata
    engine = report.db_da.engine

    variabel = Table("variabel", metadata, autoload_with=engine)

    with engine.connect() as conn:
        vars = conn.execute(
            variabel.select()
        ).fetchall()

    datasets = []

    for row in vars:
        color = "#ffffff"

        datasets.append({
            "label": row.name,
            "code": row.code,
            "borderColor": _alter_hex(color, 0.8),
            "backgroundColor": color,
            "type": "bar" if row.dim == "kWh" else "line",
            "stepped": row.dim == "euro/kWh",
            "yAxisID": f"y_{row.dim}",
            "unit": row.dim,
        })

    return datasets

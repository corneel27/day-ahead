#!/usr/bin/env bash

WATCH_DIRECTORY="${DAO_DATA_DIR:-/root/dao/data}"

SCHEDULER_PID=""
GUNICORN_PID=""
INOTIFY_PID=""
DB_CHECKED=false

start_scheduler() {
    SCHEDULER_PID=""
    if ! python3 check_config.py "$WATCH_DIRECTORY/options.yaml"; then
        echo "Scheduler paused. Fix and save the configuration in the DAO dashboard to retry."
        return 1
    fi
    if [ "$DB_CHECKED" = false ]; then
        python3 check_db.py || echo "check_db.py failed"
        DB_CHECKED=true
    fi

    echo "Starting scheduler..."

    (
        cd /root/dao/prog || exit 1
        exec python3 da_scheduler.py
    ) &

    SCHEDULER_PID=$!

    echo "Scheduler PID: $SCHEDULER_PID"
}

start_gunicorn() {
    echo "Starting gunicorn..."

    (
        cd /root/dao/webserver || exit 1
        exec gunicorn --config gunicorn_config.py app:app
    ) &

    GUNICORN_PID=$!

    echo "Gunicorn PID: $GUNICORN_PID"
}

start_inotify() {
    # Watch the directory so atomic replacements and newly migrated YAML files
    # trigger reloads as well as edits to existing JSON configurations.
    # Sometimes the files are symlinks, so we need to follow the links and
    # monitor those files as well
    local directory path target include
    directory=$(readlink -f -- "$WATCH_DIRECTORY") || directory="$WATCH_DIRECTORY"
    directory="${directory%/}/"
    local -A directories=(["$directory"]=1)
    include="^$(sed 's/[][\\.^$*+?(){}|]/\\&/g' <<< "$directory")(options|secrets)\.(json|yaml|yml)$"

    # The raw editors can atomically replace a symlink's target in another directory.
    for path in "$directory"{options,secrets}.{json,yaml,yml}; do
        [ -L "$path" ] || continue
        target=$(readlink -f -- "$path") || continue
        directories["${target%/*}/"]=1
        include+="|^$(sed 's/[][\\.^$*+?(){}|]/\\&/g' <<< "$target")$"
    done

    inotifywait -q -e close_write,moved_to \
        --include "$include" "${!directories[@]}" &
    INOTIFY_PID=$!
}

stop_scheduler() {
    if [ -n "$SCHEDULER_PID" ] &&
       kill -0 "$SCHEDULER_PID" 2>/dev/null; then

        echo "Stopping scheduler..."

        kill -TERM "$SCHEDULER_PID" 2>/dev/null
        wait "$SCHEDULER_PID" 2>/dev/null
    fi
}

stop_gunicorn() {
    if [ -n "$GUNICORN_PID" ] &&
       kill -0 "$GUNICORN_PID" 2>/dev/null; then

        echo "Stopping gunicorn..."

        kill -TERM "$GUNICORN_PID" 2>/dev/null
        wait "$GUNICORN_PID" 2>/dev/null
    fi
}

cleanup() {
    echo "Watchdog stopping..."

    if [ -n "$INOTIFY_PID" ] &&
       kill -0 "$INOTIFY_PID" 2>/dev/null; then

        kill "$INOTIFY_PID" 2>/dev/null
    fi

    stop_scheduler
    stop_gunicorn

    exit 0
}

main() {
trap cleanup SIGTERM SIGINT


# ============================================================
# Start beide processen één keer
# ============================================================

start_scheduler
start_gunicorn


# ============================================================
# Watchdog loop
# ============================================================

start_inotify

while true; do
    while true; do

        # ----------------------------------------------------
        # Scheduler gestopt/gecrasht
        # ----------------------------------------------------

        if [ -n "$SCHEDULER_PID" ] && ! kill -0 "$SCHEDULER_PID" 2>/dev/null; then

            wait "$SCHEDULER_PID" 2>/dev/null
            EXIT=$?

            if [ "$EXIT" -eq 0 ]; then
                echo "Scheduler stopped normally"
            else
                echo "Scheduler crashed with exit code $EXIT"
                sleep 2
            fi

            break
        fi


        # ----------------------------------------------------
        # Gunicorn gestopt/gecrasht
        # ----------------------------------------------------

        if ! kill -0 "$GUNICORN_PID" 2>/dev/null; then

            wait "$GUNICORN_PID" 2>/dev/null
            EXIT=$?

            if [ "$EXIT" -eq 0 ]; then
                echo "Gunicorn stopped normally"
            else
                echo "Gunicorn crashed with exit code $EXIT"
                sleep 2
            fi

            break
        fi


        # ----------------------------------------------------
        # Configuratie gewijzigd
        # ----------------------------------------------------

        if ! kill -0 "$INOTIFY_PID" 2>/dev/null; then

            echo "Configuration changed..."

            start_inotify


            # Scheduler volledig opnieuw starten
            stop_scheduler


            # Bestaande Gunicorn master reloaden.
            # NIET opnieuw starten!
            if start_scheduler && kill -0 "$GUNICORN_PID" 2>/dev/null; then
                echo "Reloading gunicorn..."
                kill -HUP "$GUNICORN_PID" 2>/dev/null
            fi
        fi

        sleep 1
    done

    # Restart only processes that exited, keeping the other service available.
    if [ -n "$SCHEDULER_PID" ] && ! kill -0 "$SCHEDULER_PID" 2>/dev/null; then
        start_scheduler
    fi
    if ! kill -0 "$GUNICORN_PID" 2>/dev/null; then
        start_gunicorn
    fi

done
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    main
fi

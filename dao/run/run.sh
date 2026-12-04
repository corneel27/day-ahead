#!/usr/bin/env bashio

# exit immediately if a command exits with a non-zero status
# set -e

dir="/config/dao_data"
if [ ! -d "$dir" ]; then
  bashio::log.info "=> directory dao_data made, files copied"
  cp -r /tmp/daodata /config/dao_data
  file=/config/dao_data/options.yaml
  if [ ! -L "$file" ]; then
    cp /config/dao_data/options_start.yaml $file
  fi
  file=/config/dao_data/secrets.yaml
  if [ ! -L "$file" ]; then
    (umask 077; cp /config/dao_data/secrets_vb.yaml "$file")
  fi
else
  bashio::log.info "=> directory dao_data exist"
fi

cd /root/dao/prog
file=../data
if [ -L "$file" ]
then
  bashio::log.info "=> /root/dao/data exist"
else
  bashio::log.info "=> /root/dao/data doesn't exist, made"
  ln -s /config/dao_data $file
fi

cd /root/dao/webserver/
file=app/static/data
if [ -L "$file" ]
then
  bashio::log.info "=> /root/dao/webserver/app/static/data exist"
else
  bashio::log.info "=> /root/dao/webserver/app/static/data doesn't exist, made"
  ln -s /config/dao_data $file
fi

export PYTHONPATH="/root:/root/dao:/root/dao/lib:/root/dao/prog"
cd /root/dao/prog
# Finish configuration migration before the watchdog starts the services.
python3 check_config.py ../data/options.yaml || exit $?
python3 check_db.py || bashio::log.info "check_db.py failed"

if [ -d /config/miplib/lib ]; then
  bashio::log.info "Copying saved miplib-binaries"
  cp -a /config/miplib miplib
elif bashio::config.true 'use_self_compiled_miplib'; then
  bashio::log.info "Building new miplib-binaries"
  chmod a+x build_miplib.sh
  ./build_miplib.sh
fi

if [ -d miplib/lib ]; then
  export PMIP_CBC_LIBRARY="/root/dao/prog/miplib/lib/libCbc.so"
  export LD_LIBRARY_PATH="/root/dao/prog/miplib/lib"
  echo 'export PMIP_CBC_LIBRARY="/root/dao/prog/miplib/lib/libCbc.so"' >> ~/.bashrc
  echo 'export LD_LIBRARY_PATH="/root/dao/prog/miplib/lib/"' >> ~/.bashrc
fi

cd /root/dao/prog
exec bash ./watchdog.sh

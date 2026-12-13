#!/bin/bash
# bash script to start, stop or restart genmon. the script calls genloader.py
# with the needed command line parameters
#-------------------------------------------------------------------------------
PARAMS=""
genmondir="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
pythoncommand="python3"
config_args=()
found_action=false
managedpackages=false
service=""
# where genmonmaint.sh -S installs the systemd service (changed by the tests)
systemd_dir="${GENMON_SYSTEMD_DIR:-/etc/systemd/system}"


#-------------------------------------------------------------------------------
function env_activate() {

  if [ "$managedpackages" = true ] ; then
    source $genmondir/genenv/bin/activate
  fi
}
#-------------------------------------------------------------------------------
function env_deactivate() {
  if [ "$managedpackages" = true ] ; then
    deactivate
  fi
}
#-------------------------------------------------------------------------------
function checkmanagedpackages() {

  #  /usr/lib/python3.11/EXTERNALLY-MANAGED
  pythonmajor=$($pythoncommand -c 'import sys; print(sys.version_info.major)')
  pythonminor=$($pythoncommand -c 'import sys; print(sys.version_info.minor)')
  managedfile="/usr/lib/python$pythonmajor.$pythonminor/EXTERNALLY-MANAGED"

  if [ -f $managedfile ]; then
      pythoncommand="$genmondir/genenv/bin/python"
      managedpackages=true
      echo "using binary: $pythoncommand"
  fi
}
#-------------------------------------------------------------------------------
# The systemd service of the copy of genmon with config folder $1, i.e.
# genmon@etc-genmon.service for /etc/genmon (see systemd/genmon@.service).
# Nothing if the system has no systemd.
function servicename() {
  local folder
  command -v systemd-escape >/dev/null 2>&1 || return 0
  folder=$(realpath -m "$1" 2>/dev/null) || return 0
  echo "genmon@$(systemd-escape --path "$folder").service"
}
#-------------------------------------------------------------------------------
# The service for config folder $1, if genmonmaint.sh -S on installed it
function installedservice() {
  local name
  command -v systemctl >/dev/null 2>&1 || return 0
  name=$(servicename "$1")
  if [ -n "$name" ] && [ -f "$systemd_dir/$name.d/genmon.conf" ]; then
    echo "$name"
  fi
}
#-------------------------------------------------------------------------------
function printhelp(){
  echo "usage: "
  echo " "
  echo "./startgenmon.sh <options> start|stop|restart|hardstop"
  echo ""
  echo "valid options:"
  echo "   -h      display help"
  echo "   -c      path of config files (trailing slash optional)"
  echo ""
}

#-------------------------------------------------------------------------------
# main
while (( "$#" )); do
  case "$1" in
    -p)
      # Python 2 is no longer supported. -p is still accepted and ignored,
      # since older installs added "-p 3" to the crontab entry
      shift
      if [ -n "$1" ] && [ "${1:0:1}" != "-" ]; then
        shift
      fi
      ;;
    -c)
      if [ -n "$2" ] && [ ${2:0:1} != "-" ]; then
        config_args=(-c "$2")
        shift 2
      else
        echo "Error: Argument for $1 is missing" >&2
        exit 1
      fi
      ;;
    -h)
     printhelp
     exit 0
    ;;
    -*) # unsupported flags
      echo "Error: Unsupported flag $1" >&2
      exit 1
      ;;
    *) # preserve positional arguments
      PARAMS="$PARAMS $1"
      shift
      ;;
  esac
done
checkmanagedpackages
# a copy of genmon started by its systemd service is started and stopped by
# systemd (genmonmaint.sh -S), so systemd knows if it is running
service=$(installedservice "${config_args[1]:-/etc/genmon/}")
if [ -n "$service" ]; then
  echo "using the systemd service $service"
fi
for val in $PARAMS; do
  case "$val" in
    start)
      echo "Starting genmon python scripts"
      found_action=true
      if [ -n "$service" ]; then
        sudo systemctl start "$service"
      else
        env_activate
        sudo $pythoncommand "$genmondir/genloader.py" -s "${config_args[@]}"
        env_deactivate
      fi
      ;;
    stop)
      found_action=true
      echo "Stopping genmon python scripts"
      if [ -n "$service" ]; then
        sudo systemctl stop "$service"
      else
        env_activate
        sudo $pythoncommand "$genmondir/genloader.py" -x "${config_args[@]}"
        env_deactivate
      fi
      ;;
    hardstop)
      found_action=true
      echo "Hard Stopping genmon python scripts"
      if [ -n "$service" ]; then
        # only the programs of this service, not other copies of genmon
        sudo systemctl kill --signal=SIGKILL "$service"
        sudo systemctl stop "$service"
      else
        env_activate
        sudo $pythoncommand "$genmondir/genloader.py" -z "${config_args[@]}"
        env_deactivate
      fi
      ;;
    restart)
      found_action=true
      echo "Restarting genmon python scripts"
      if [ -n "$service" ]; then
        sudo systemctl restart "$service"
      else
        env_activate
        sudo $pythoncommand "$genmondir/genloader.py" -r "${config_args[@]}"
        env_deactivate
      fi
      ;;
    *)
      #
      echo "Additional command found: " $val
      ;;
  esac
done

if [ "$found_action" = false ] ; then
  echo "Invalid command. Valid commands are start, stop, restart or hardstop."
fi

exit 0

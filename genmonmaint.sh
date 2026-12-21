#!/bin/bash

genmondir="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
linetoadd="@reboot sleep 30 && /bin/bash $genmondir/startgenmon.sh start"
installnotice="This script will install libraries needed by genmon. \
This script assumes you have already downloaded the genmon project via 'git'. \
This script will optionally copy the config files to the configuration \
directory. This script will not test the serial port. This script requires \
internet access to download the needed libraries. Press any key to continue.  "
updatenotice="This script will update genmon to the latest version from the github \
repository. This script requires internet access. If you have modified any \
files in the genmon directory, they will be overwritten. Configuration files \
in the configuration directory will not be overwritten.  \
Continue? (y/n)  "

pipoptions="--prefer-binary"
pythoncommand="python3"
OPTIND=1         # Reset in case getopts has been used previously in the shell.
config_path="/etc/genmon/"
restore_file="genmon_backup.tar.gz"
log_path="/var/log/"
install_opt=false
backup_opt=false
restore_opt=false
log_opt=false
refresh_opt=false
addonlibraries_opt=false
update_opt=false
noprompt_opt=false
cleanpython_opt=false
service_opt=""
# where the systemd service is installed (changed by the tests)
systemd_dir="${GENMON_SYSTEMD_DIR:-/etc/systemd/system}"
# where -S user puts the sudoers rule (changed by the tests)
sudoers_dir="${GENMON_SUDOERS_DIR:-/etc/sudoers.d}"
# the user -S user runs genmon as, its home folder, and the groups it joins
# (the ones that exist): serial ports, GPIO, I2C, SPI, Bluetooth, vcgencmd
service_user="genmon"
service_user_home="/var/lib/genmon"
service_user_groups="dialout gpio i2c spi bluetooth video"
# -S user moves logs from /var/log/ (the old default) to this folder of their
# own (changed by the tests)
service_log_folder="${GENMON_SERVICE_LOG_FOLDER:-/var/log/genmon/}"
copyfiles_opt=false
update_os=false
managedpackages=false
configfilescopied=false
useserial=true
operating_system="Unknown"
is_raspbian=true
# the user this copy of genmon runs as when it does not run as root (-S user):
# the User= of its systemd service, empty when genmon runs as root
genmon_user=""
# the options given, for the message of as_root
script_args=("$@")

#-------------------------------------------------------------------------------
# Running commands with the rights they need. genmon runs as root (the
# default) or as a user of its own that owns genmon's folder, Python
# environment, config folder and log folder (genmon_user).
#
#   as_genmon  a command on genmon's own files. As root when genmon runs as
#              root (with sudo if needed, as before), as genmon_user when it
#              runs as that user, so the files stay its own.
#   as_root    a command that always needs root: apt-get, crontab, systemd,
#              files outside genmon's folders. Run as genmon_user (for example
#              an update from the web page) it stops with a message saying
#              what to run instead: genmon_user can not use sudo for these.
function as_genmon() {
  if [ -z "$genmon_user" ]; then
    if [ "$EUID" -eq 0 ]; then
      "$@"
    else
      sudo "$@"
    fi
  elif [ "$(id -un)" = "$genmon_user" ]; then
    "$@"
  else
    sudo -u "$genmon_user" "$@"
  fi
}
#-------------------------------------------------------------------------------
function as_root() {
  if [ "$EUID" -eq 0 ]; then
    "$@"
  elif [ -n "$genmon_user" ] && [ "$(id -un)" = "$genmon_user" ]; then
    echo "ERROR: this needs root ($1): run as an administrator: sudo bash $genmondir/genmonmaint.sh ${script_args[*]}" >&2
    return 1
  else
    sudo "$@"
  fi
}

#-------------------------------------------------------------------------------
check_os(){

  source /etc/os-release
  operating_system=$NAME
  echo "The operating system is: $NAME"
  echo "OS version is: $VERSION_ID"
  if [[ $operating_system == *"Ubuntu"* ]]; then
     is_raspbian=false
  fi

}

#-------------------------------------------------------------------------------
is_pifive() {
  grep -q "^Revision\s*:\s*[ 123][0-9a-fA-F][0-9a-fA-F]4[0-9a-fA-F][0-9a-fA-F][0-9a-fA-F]$" /proc/cpuinfo
  return $?
}

#-------------------------------------------------------------------------------
function env_activate() {

  if [ "$managedpackages" = true ] ; then
    source "$genmondir/genenv/bin/activate"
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

  if [ -f "$managedfile" ]; then
      managedpackages=true
      echo "Managed system packages found"
      if [ ! -d "$genmondir/genenv" ]; then
        # create the virtual environment
        as_root apt-get -yqq install python3-venv
        echo "Setting up virtual python environment for genmon"
        "$pythoncommand" -m venv "$genmondir/genenv"
      else
        echo "Python virtual environment found"
      fi
      pythoncommand="$genmondir/genenv/bin/python"
  fi
}

#-------------------------------------------------------------------------------
function cleanpython() {

  echo "Removing *.pyc files..."
  as_genmon rm "$genmondir"/genmonlib/*.pyc
  echo "Done."
}
#-------------------------------------------------------------------------------
function checkpython() {

  if command -v $pythoncommand >/dev/null 2>&1; then
    echo "Python is installed."
  else
    echo "Python is not present on this system. Genmon requires python." >&2 && exit 1
  fi

}
#-------------------------------------------------------------------------------
# The oldest Python a version of genmon supports, from the MIN_PYTHON line in
# genmonlib/program_defaults.py, i.e. "3.9". $1 is the text of that file.
# Prints 3.9 (genmon 2.0) if the line is not found.
function minpython() {

  local minimum
  minimum=$(printf '%s\n' "$1" | sed -n 's/^ *MIN_PYTHON = (\([0-9][0-9]*\), *\([0-9][0-9]*\)).*/\1.\2/p' | head -n 1)
  echo "${minimum:-3.9}"
}
#-------------------------------------------------------------------------------
# True if this Python is version $1 (i.e. 3.9) or later
function pythonatleast() {

  "$pythoncommand" -c 'import sys; sys.exit(0 if sys.version_info >= tuple(int(n) for n in sys.argv[1].split(".")) else 1)' "$1" >/dev/null 2>&1
}
#-------------------------------------------------------------------------------
# Checked before an install or update so neither leaves a genmon that will not
# start. The minimum is MIN_PYTHON in genmonlib/program_defaults.py. Lines starting with
# "ERROR: " are shown on the web page when an update stops (genserv.py Update).
function checkpythonversion() {

  local minimum
  minimum=$(minpython "$(cat "$genmondir/genmonlib/program_defaults.py" 2>/dev/null)")
  if ! pythonatleast "$minimum"; then
    echo "ERROR: Genmon requires Python $minimum or later. This system has $("$pythoncommand" -V 2>&1)." >&2
    echo "Upgrade the operating system to one with Python $minimum or later, then install genmon." >&2
    exit 1
  fi
}
#-------------------------------------------------------------------------------
# The same check for the version an update would install (it may need a newer
# Python than this one). Run after "git fetch", before the files change.
function checknewpythonversion() {

  local minimum
  minimum=$(minpython "$(genmongit show origin/master:genmonlib/program_defaults.py 2>/dev/null)")
  if ! pythonatleast "$minimum"; then
    echo "ERROR: The new version of genmon requires Python $minimum or later. This system has $("$pythoncommand" -V 2>&1). Genmon was not updated." >&2
    exit 1
  fi
}
#-------------------------------------------------------------------------------
# This function copy all config files to the target install directory
function copyconffiles() {
    [ -d "$config_path" ] || as_root mkdir -p "$config_path"
    as_genmon cp "$genmondir"/conf/*.conf "$config_path"
}
#-------------------------------------------------------------------------------
# Remove packages a library installs by mistake (bleson installs its own
# "tests" package, which hides genmon's tests folder). See genloader.py.
function removestraypackages() {
  as_genmon "$pythoncommand" -c 'import sys; sys.path.insert(0, sys.argv[1]); from genloader import Loader; Loader.RemoveStrayPackages()' "$genmondir"
}
#-------------------------------------------------------------------------------
# genmon's Python environment (genenv) belongs to the owner of the genmon
# folder, not root, so genmon can install libraries without root (see
# InstallLibrary in genloader.py). pip runs with sudo here, so the files it
# added are given back afterwards. Nothing to do for the system Python, or
# when genmon runs as its own user (pip ran as that user).
function fixenvowner() {
  [ -z "$genmon_user" ] || return 0
  if [ "$managedpackages" = true ] && [ -d "$genmondir/genenv" ]; then
    as_genmon chown -R "$(stat -c "%U:%G" "$genmondir")" "$genmondir/genenv"
  fi
}
#-------------------------------------------------------------------------------
# This function will update the pip libraries used
function updatelibraries() {

  echo "Updating libraries...."
  as_genmon "$pythoncommand" -m pip install --upgrade -r "$genmondir/requirements.txt" -U "$pipoptions"
  removestraypackages
  installgpio
  fixenvowner
  echo "Done."
}
#-------------------------------------------------------------------------------
# Install the libraries and OS packages the enabled add-ons need (genloader.py
# -d). genloader.log gives this command when genmon, running without root,
# could not install them itself.
function installaddonlibraries() {

  local result
  echo "Installing the libraries for the enabled add-ons...."
  as_genmon "$pythoncommand" "$genmondir/genloader.py" -d -c "$config_path"
  result=$?
  fixenvowner
  return $result
}

#-------------------------------------------------------------------------------
# Install the GPIO library. rpi-lgpio provides the RPi.GPIO API on top of lgpio
# and works on all Pi models (required on the Pi 5). Fall back to the original
# RPi.GPIO if lgpio can not be installed (e.g. older OS without liblgpio-dev).
function installgpio() {

  echo "Installing GPIO library...."
  # needed to build lgpio from source if no binary wheel exists; may not exist on older OS
  as_root apt-get -yqq install liblgpio-dev || echo "liblgpio-dev not available on this OS"

  # RPi.GPIO and rpi-lgpio install the same module files, so they can not coexist
  if as_genmon "$pythoncommand" -m pip show RPi.GPIO >/dev/null 2>&1; then
    echo "Removing RPi.GPIO (replacing with rpi-lgpio)"
    if ! as_genmon "$pythoncommand" -m pip uninstall -y RPi.GPIO >/dev/null 2>&1; then
      # pip can not remove RPi.GPIO installed by the OS package manager (e.g.
      # python3-rpi.gpio on Bullseye and older, where no managed python
      # environment is used). RPi.GPIO works on these systems, so keep it.
      # The Pi 5 requires Bookworm (managed environment), so it never gets here.
      echo "RPi.GPIO was installed by the OS and can not be removed by pip, keeping it"
      return 0
    fi
    as_genmon "$pythoncommand" -m pip uninstall -y rpi-lgpio >/dev/null 2>&1
  fi

  if as_genmon "$pythoncommand" -m pip install --upgrade rpi-lgpio "$pipoptions" && \
     as_genmon "$pythoncommand" -c "import lgpio, RPi.GPIO" >/dev/null 2>&1; then
    echo "Installed rpi-lgpio"
    return 0
  fi

  if is_pifive; then
    echo "ERROR: rpi-lgpio could not be installed. GPIO add-ons will not work on a Raspberry Pi 5."
    return 1
  fi

  echo "rpi-lgpio not available on this system, falling back to RPi.GPIO"
  as_genmon "$pythoncommand" -m pip uninstall -y rpi-lgpio >/dev/null 2>&1
  as_genmon "$pythoncommand" -m pip install --upgrade RPi.GPIO "$pipoptions"
}

#-------------------------------------------------------------------------------
# This function will setup the serial port
function setupserial() {
  pushd "$genmondir" || return 1
  cd OtherApps || return 1
  # we will leave bluetooth on. Pi4 and earlier devices the serial port 
  # has a conflict unless you use the -b option
  as_root "$pythoncommand" serialconfig.py -e -b
  echo "Finished setting up the serial port."
  popd || return 1
}

#-------------------------------------------------------------------------------
# This function will install rpirtscts program needed for the LTE modem
function installrpirtscts() {
    echo "Installing rpirtscts..."
    pushd "$genmondir" || return 1
    cd ~ || return 1
    git clone https://github.com/mholling/rpirtscts.git
    cd rpirtscts || return 1
    make
    as_root cp ./rpirtscts /usr/local/bin/rpirtscts
    echo "Finished installing rpirtscts."
    popd || return 1
}
#-------------------------------------------------------------------------------
# This function will install the required libraries for genmon
function installgenmon() {

    echo "Installing genmon package requirements...."
    # possibly use "sudo easy_install3 -U pip"
    as_root apt-get -yqq update
    as_root apt-get -yqq install python3-pip
    as_root apt-get -yqq install build-essential libssl-dev libffi-dev python3-dev cargo swig
    as_root apt-get -yqq install cmake
    # upgrade setuptools for the environment
    as_genmon "$pythoncommand" -m pip install --upgrade setuptools

    as_genmon "$pythoncommand" -m pip install -r "$genmondir/requirements.txt" "$pipoptions"
    removestraypackages
    installgpio
    fixenvowner

    as_genmon chmod 775 "$genmondir/startgenmon.sh"
    as_genmon chmod 775 "$genmondir/genmonmaint.sh"
    installrpirtscts

    if [ -z "$2" ] && [ "$1" != "noprompt" ]; then    # Is parameter #1 zero length?
        read -r -p "Copy configuration files to $config_path? (y/n)?" choice
        case "$choice" in
          y|Y ) echo "Copying *.conf files to $config_path"
            copyconffiles
            configfilescopied=true
            ;; # yes choice
          n|N ) echo "Not copying *.conf to $config_path"
            ;; # no choice
          *)
            echo "Invalid choice, not copying conf files"
            ;;  # default choice
        esac
    else
        copyconffiles
        configfilescopied=true
    fi

    if [ "$configfilescopied" = true ] && [ -z "$2" ] && [ "$1" != "noprompt" ]; then    # Is parameter #1 zero length?
      read -r -p "What type of connection from genmon to the controller? S=Onboard Serial, T=Network, Serial over TCP/IP Bridge, U=USB Serial (s/t/u)?" choice
      case "$choice" in
        s|S ) echo "Setting up serial onboard port..."
          if is_pifive || [ "$is_raspbian" = false ]; then
            # on a raspberry pi 5 or Ubuntu use /dev/ttyAMA0 instead of /dev/serial0
            echo "Using port /dev/ttyAMA0"
            as_genmon sed -i 's/\/dev\/serial0/\/dev\/ttyAMA0/gI' "${config_path}genmon.conf"
          fi
          ;; # serial, nothing to do if pi 4 or lower
        t|T ) echo "Network connection used for serial over TCP/IP. Not setting up onboard serial port"
          as_genmon sed -i 's/use_serial_tcp = False/use_serial_tcp = True/gI' "${config_path}genmon.conf"
          useserial=false
          ;; # TCP/IP bridge
        u|U ) echo "USB serial. Not setting up onboard serial port, using USB serial /dev/ttyUSB0"
          as_genmon sed -i 's/\/dev\/serial0/\/dev\/ttyUSB0/gI' "${config_path}genmon.conf"
          useserial=false
          ;; # USB Connection
        *)
          echo "Invalid choice, defaulting to onboard serial"
          ;;  # default choice
      esac
    fi

    if [ "$useserial" = true ]; then
      if [ -z "$2" ] && [ "$1" != "noprompt" ]; then    # Is parameter #1 zero length?
        read -r -p "Setup the raspberry pi onboard serial port? (y/n)?" choice
        case "$choice" in
          y|Y ) echo "Setting up serial port..."
            setupserial
            ;; # yes choice
          n|N ) echo "Not setting up serial port"
            ;; # no choice
          *)
            echo "Invalid choice, not setting up serial port"
            ;;  # default choice
        esac
      else
          setupserial
      fi
    fi
    echo "Done."
}

#-------------------------------------------------------------------------------
# The systemd service of the copy of genmon with config folder $1, i.e.
# genmon@etc-genmon.service for /etc/genmon (see systemd/genmon@.service).
# Nothing if the system has no systemd. The same as in startgenmon.sh.
function servicename() {
  local folder
  command -v systemd-escape >/dev/null 2>&1 || return 0
  folder=$(realpath -m "$1" 2>/dev/null) || return 0
  echo "genmon@$(systemd-escape --path "$folder").service"
}
#-------------------------------------------------------------------------------
# The service for config folder $1, if it is installed (-S on)
function installedservice() {
  local name
  command -v systemctl >/dev/null 2>&1 || return 0
  name=$(servicename "$1")
  if [ -n "$name" ] && [ -f "$systemd_dir/$name.d/genmon.conf" ]; then
    echo "$name"
  fi
}
#-------------------------------------------------------------------------------
# The user the service of config folder $1 runs genmon as (its User=), empty
# when there is no service or it runs genmon as root
function serviceuser() {
  local name
  name=$(installedservice "$1")
  [ -n "$name" ] || return 0
  sed -n 's/^User=\([^[:space:]]*\)[[:space:]]*$/\1/p' "$systemd_dir/$name.d/genmon.conf" | tail -n 1
}
#-------------------------------------------------------------------------------
# The config folder a crontab line starts genmon with ($1): its -c, or
# /etc/genmon
function crontabconfig() {
  local folder="/etc/genmon/"
  if [[ "$1" =~ [[:space:]]-c[[:space:]]+([^[:space:]]+) ]]; then
    folder="${BASH_REMATCH[1]}"
  fi
  realpath -m "$folder"
}
#-------------------------------------------------------------------------------
# True if crontab line $1 starts this copy of genmon (config folder
# $config_path). Other copies have their own lines.
function crontabisthiscopy() {
  [[ "$1" == *startgenmon.sh* ]] && [[ "$1" != \#* ]] && \
    [ "$(crontabconfig "$1")" = "$(realpath -m "$config_path")" ]
}
#-------------------------------------------------------------------------------
# Remove the crontab line that starts this copy of genmon at boot
function removecrontabline() {
  local current updated line removed=false
  current=$(mktemp)
  updated=$(mktemp)
  # shellcheck disable=SC2024  # root's crontab, saved to a temp file
  as_root crontab -l > "$current" 2>/dev/null
  while IFS= read -r line || [ -n "$line" ]; do
    if crontabisthiscopy "$line"; then
      echo "Removing from crontab: $line" >&2
      removed=true
    else
      printf '%s\n' "$line"
    fi
  done < "$current" > "$updated"
  if [ "$removed" = true ]; then
    as_root crontab "$updated"
  fi
  rm -f "$current" "$updated"
}
#-------------------------------------------------------------------------------
# The log folder of config folder $1: loglocation in its genmon.conf, or
# /var/log/ (genmon's default when it is not set)
function loglocation() {
  local value
  value=$(sed -n 's/^[[:space:]]*loglocation[[:space:]]*=[[:space:]]*\(.*[^[:space:]]\)[[:space:]]*$/\1/p' "$1genmon.conf" 2>/dev/null | tail -n 1)
  echo "${value:-/var/log/}"
}
#-------------------------------------------------------------------------------
# Set loglocation in the genmon.conf of config folder $1 to $2: the line is
# changed, or added under [GenMon]. Copied over the file, which keeps its owner.
function setloglocation() {
  local conf="$1genmon.conf" has=0 tmp
  grep -q '^[[:space:]]*loglocation[[:space:]]*=' "$conf" && has=1
  tmp=$(mktemp)
  awk -v loc="$2" -v has="$has" '
    /^[[:space:]]*loglocation[[:space:]]*=/ { print "loglocation = " loc; next }
    { print }
    !has && /^\[GenMon\][[:space:]]*$/ { print "loglocation = " loc }' "$conf" > "$tmp" &&
    as_root cp "$tmp" "$conf"
  rm -f "$tmp"
}
#-------------------------------------------------------------------------------
# True if folder $1 is genmon's own ("genmon" in its path), so all of it can
# be given to genmon's user. A shared folder (e.g. /var/log or a home folder)
# is never changed.
function genmonfolder() {
  [[ "$(realpath -m "$1")" == *genmon* ]]
}
#-------------------------------------------------------------------------------
# The path of program $1 as sudo finds it (its secure_path)
function systempath() {
  local folder
  for folder in /usr/sbin /usr/bin /sbin /bin; do
    if [ -x "$folder/$1" ]; then
      echo "$folder/$1"
      return 0
    fi
  done
  echo "/usr/sbin/$1"
}
#-------------------------------------------------------------------------------
# The sudoers file of service $1 (a file name sudo reads: no dot)
function sudoersfile() {
  local base="${1%.service}"
  echo "$sudoers_dir/${base//[^A-Za-z0-9_-]/_}"
}
#-------------------------------------------------------------------------------
# What genmon's user may run as root, for service $1: restart the computer,
# shut it down (genserv), and start, stop or restart its own service
# (startgenmon.sh). Only programs the user can not change: never a file in
# genmon's folder. Checked with visudo before it is installed.
function writesudoers() {
  local name="$1" unit file tmp systemctl action
  unit=$(printf '%s' "$name" | sed 's/[\\,:=]/\\&/g')
  file=$(sudoersfile "$name")
  systemctl=$(systempath systemctl)
  tmp=$(mktemp)
  {
    echo "# written by genmonmaint.sh -S user for the genmon in $genmondir"
    echo "# (config folder $config_path): what genmon may run as root"
    printf '%s ALL=(root) NOPASSWD: %s "", %s -h' "$service_user" "$(systempath reboot)" "$(systempath shutdown)"
    for action in start stop restart; do
      printf ', %s %s %s' "$systemctl" "$action" "$unit"
    done
    printf ', %s kill --signal\\=SIGKILL %s\n' "$systemctl" "$unit"
  } > "$tmp"
  if ! as_root visudo -cqf "$tmp"; then
    echo "ERROR: the sudoers rule for genmon is not valid:" >&2
    cat "$tmp" >&2
    rm -f "$tmp"
    return 1
  fi
  as_root mkdir -p "$sudoers_dir"
  as_root cp "$tmp" "$file" && as_root chmod 0440 "$file"
  rm -f "$tmp"
}
#-------------------------------------------------------------------------------
# Remove the sudoers rule of service $1, if there is one
function removesudoers() {
  local file
  file=$(sudoersfile "$1")
  if [ -f "$file" ]; then
    as_root rm -f "$file"
  fi
}
#-------------------------------------------------------------------------------
# True if genmon's user can reach folder $1 (it can get into the folders above
# it; the nearest one that exists, for a folder that is made later)
function userreaches() {
  local above
  above=$(dirname "$(realpath -m "$1")")
  while [ ! -d "$above" ] && [ "$above" != "/" ]; do
    above=$(dirname "$above")
  done
  sudo -u "$service_user" test -x "$above"
}
#-------------------------------------------------------------------------------
# Make genmon's user (or give it the groups that exist)
function createuser() {
  local group
  if ! id "$service_user" > /dev/null 2>&1; then
    echo "Creating the user $service_user..."
    if ! as_root useradd --system --user-group --create-home --home-dir "$service_user_home" \
        --shell /usr/sbin/nologin "$service_user"; then
      echo "ERROR: the user $service_user could not be created" >&2
      return 1
    fi
  fi
  for group in $service_user_groups; do
    if getent group "$group" > /dev/null 2>&1; then
      as_root usermod -aG "$group" "$service_user"
    fi
  done
}
#-------------------------------------------------------------------------------
# True if add-on $1 is enabled in genloader.conf
function addonenabled() {
  sed -n "/^\[$1\]/,/^\[/p" "${config_path}genloader.conf" 2>/dev/null | \
    grep -qiE '^[[:space:]]*enable[[:space:]]*=[[:space:]]*true'
}
#-------------------------------------------------------------------------------
# A note for each file or folder in genmon's settings that its user can not
# write (e.g. a path in a home folder from an older install)
function checkuserpaths() {
  local conf_setting conf setting value folder
  for conf_setting in genmon:outagelog genmon:kwlog genmon:fuel_log genlog:filename gencustomgpio:output_path; do
    conf="${config_path}${conf_setting%%:*}.conf"
    setting="${conf_setting#*:}"
    value=$(sed -n "s/^[[:space:]]*${setting}[[:space:]]*=[[:space:]]*\(.*[^[:space:]]\)[[:space:]]*$/\1/p" "$conf" 2>/dev/null | tail -n 1)
    [ -n "$value" ] || continue
    folder="$value"
    [[ "$value" == */ ]] || folder=$(dirname "$value")
    if ! sudo -u "$service_user" test -w "$folder"; then
      echo "NOTE: $setting in $(basename "$conf") is $value: $service_user can not write there. Change it to a folder of genmon's (e.g. $config_path)."
    fi
  done
}
#-------------------------------------------------------------------------------
# What -S user needs before anything is changed: systemd, genmon's Python
# environment, folders that can be given to the user. Prints the log folder.
function checkusermode() {
  local logfolder folder
  if [ -z "$(servicename "$config_path")" ] || ! command -v systemctl > /dev/null 2>&1; then
    echo "ERROR: this system does not have systemd, which -S user needs" >&2
    return 1
  fi
  if [ ! -x "$genmondir/genenv/bin/python" ]; then
    echo "ERROR: -S user needs genmon's Python environment ($genmondir/genenv, made by -i on Raspberry Pi OS Bookworm or later)" >&2
    return 1
  fi
  logfolder=$(loglocation "$config_path")
  # the old default: a folder of its own instead
  if [ "${logfolder%/}" = "/var/log" ]; then
    logfolder="$service_log_folder"
  fi
  for folder in "$config_path" "$logfolder"; do
    if ! genmonfolder "$folder"; then
      echo "ERROR: $folder is not a folder of genmon's own (\"genmon\" in its path), so it is not given to the user $service_user. Use a folder of its own." >&2
      return 1
    fi
  done
  echo "$logfolder"
}
#-------------------------------------------------------------------------------
# Start this copy of genmon at boot with a systemd service (-S on) instead
# of crontab. Its settings (the genmon folder and Python) are in a file of
# its own, so each copy of genmon has its own service. With $1 "user" (-S
# user) the service runs genmon as a user of its own (service_user), which
# owns genmon's folder, config folder and log folder; a sudoers rule lets it
# restart or shut down the computer and start or stop its own service.
function installservice() {
  local usermode="$1" name dropin python logfolder folder
  name=$(servicename "$config_path")
  if [ -z "$name" ] || ! command -v systemctl >/dev/null 2>&1; then
    echo "ERROR: this system does not have systemd, genmon is still started from crontab" >&2
    return 1
  fi
  python=$(command -v "$pythoncommand")
  dropin="$systemd_dir/$name.d"
  if [ "$usermode" = "user" ]; then
    logfolder=$(checkusermode) || return 1
    python="$genmondir/genenv/bin/python"
    createuser || return 1
    # a folder in a home folder (e.g. /home/pi/genmon) can not be reached by
    # another user: home folders are private
    if ! sudo -u "$service_user" test -x "$(dirname "$genmondir")"; then
      echo "ERROR: the user $service_user can not reach $genmondir (a home folder is private). Install genmon in /opt/genmon:" >&2
      echo "    sudo git clone https://github.com/jgyates/genmon.git /opt/genmon" >&2
      echo "    sudo bash /opt/genmon/genmonmaint.sh -i -c $config_path    (do not copy the config files, do not start genmon at boot)" >&2
      echo "    sudo bash /opt/genmon/genmonmaint.sh -S user -c $config_path" >&2
      return 1
    fi
    for folder in "$config_path" "$logfolder"; do
      if ! userreaches "$folder"; then
        echo "ERROR: the user $service_user can not reach $folder (a home folder is private). Use a folder such as /etc/genmon/ for the config files (-c) or /var/log/genmon/ for the logs (loglocation)." >&2
        return 1
      fi
    done
  fi
  echo "Installing the systemd service $name..."
  # stopped first: the service starts it again
  bash "$genmondir/startgenmon.sh" stop -c "$config_path"
  if [ "$usermode" = "user" ]; then
    if [ "$(loglocation "$config_path")" != "$logfolder" ]; then
      echo "genmon's logs are now in $logfolder (loglocation in ${config_path}genmon.conf)"
      setloglocation "$config_path" "$logfolder"
    fi
    as_root mkdir -p "$logfolder"
    echo "Giving $genmondir, $config_path and $logfolder to the user $service_user..."
    as_root chown -R "$service_user:$service_user" "$genmondir" "$config_path" "$logfolder"
    genmon_user="$service_user"
  else
    removesudoers "$name"
  fi
  as_root mkdir -p "$dropin"
  as_root cp "$genmondir/systemd/genmon@.service" "$systemd_dir/genmon@.service"
  {
    echo "# written by genmonmaint.sh -S ${usermode:-on}, see genmon@.service"
    echo "[Service]"
    echo "Environment=\"GENMON_DIR=$genmondir\" \"GENMON_PYTHON=$python\""
    echo "WorkingDirectory=$genmondir"
    if [ "$usermode" = "user" ]; then
      echo "User=$service_user"
      echo "Group=$service_user"
      # ports below 1024 (HTTPS 443, SNMP 161); Bluetooth for genmopeka
      if addonenabled genmopeka; then
        echo "AmbientCapabilities=CAP_NET_BIND_SERVICE CAP_NET_RAW CAP_NET_ADMIN"
      else
        echo "AmbientCapabilities=CAP_NET_BIND_SERVICE"
      fi
    fi
  } | as_root tee "$dropin/genmon.conf" > /dev/null
  if [ "$usermode" = "user" ] && ! writesudoers "$name"; then
    servicefailed "$name" "$dropin"
    return 1
  fi
  if [ "$usermode" = "user" ]; then
    # restarted: it may already run (as root, -S on)
    if ! as_root systemctl daemon-reload || ! as_root systemctl enable "$name" || \
        ! as_root systemctl restart "$name"; then
      servicefailed "$name" "$dropin"
      return 1
    fi
  elif ! as_root systemctl daemon-reload || ! as_root systemctl enable --now "$name"; then
    servicefailed "$name" "$dropin"
    return 1
  fi
  removecrontabline
  if [ "$usermode" = "user" ]; then
    checkuserpaths
    echo "genmon now runs as the user $service_user, started by the systemd service $name."
  else
    echo "genmon is now started by the systemd service $name."
  fi
  echo "To see it:"
  echo "    systemctl status $name"
  echo "    journalctl -u $name -b"
}
#-------------------------------------------------------------------------------
# The service ($1, settings folder $2) could not be started: back to crontab
function servicefailed() {
  echo "ERROR: the systemd service could not be started, genmon is still started from crontab" >&2
  as_root systemctl disable "$1" > /dev/null 2>&1
  as_root rm -f "$2/genmon.conf"
  as_root rmdir "$2" 2>/dev/null
  removesudoers "$1"
  as_root systemctl daemon-reload
  genmon_user=""
  bash "$genmondir/startgenmon.sh" start -c "$config_path"
}
#-------------------------------------------------------------------------------
# Go back to starting this copy of genmon from crontab (-S off)
function removeservice() {
  local name dropin
  name=$(installedservice "$config_path")
  if [ -z "$name" ]; then
    echo "No genmon systemd service is installed for $config_path"
    return 0
  fi
  dropin="$systemd_dir/$name.d"
  echo "Removing the systemd service $name..."
  as_root systemctl disable --now "$name"
  # only our file: a user's own settings (systemctl edit) stay
  as_root rm -f "$dropin/genmon.conf"
  removesudoers "$name"
  genmon_user=""
  as_root rmdir "$dropin" 2>/dev/null
  # the template is kept while another copy of genmon uses it
  if ! compgen -G "$systemd_dir/genmon@*.service.d/genmon.conf" > /dev/null; then
    as_root rm -f "$systemd_dir/genmon@.service"
  fi
  as_root systemctl daemon-reload
  updatecrontab
  bash "$genmondir/startgenmon.sh" start -c "$config_path"
}
#-------------------------------------------------------------------------------
# Start this copy of genmon (config folder $config_path) at boot from root's
# crontab: add its line, or correct it (e.g. an old "-p 3" or a moved genmon
# folder). The lines of other copies of genmon are kept as they are.
function updatecrontab() {

    local service current updated line found=false changed=false
    service=$(installedservice "$config_path")
    if [ -n "$service" ]; then
        echo "genmon is started by the systemd service $service, crontab not changed"
        return 0
    fi

    current=$(mktemp)
    updated=$(mktemp)
    # shellcheck disable=SC2024  # root's crontab, saved to a temp file
    as_root crontab -l > "$current" 2>/dev/null
    # messages go to stderr: the lines written here are the new crontab
    while IFS= read -r line || [ -n "$line" ]; do
        if crontabisthiscopy "$line"; then
            if [ "$found" = true ]; then
                # it would start genmon twice
                echo "Removing a second crontab entry for this copy of genmon: $line" >&2
                changed=true
                continue
            fi
            found=true
            if [ "$line" != "$linetoadd" ]; then
                echo "Crontab has an incorrect configuration, updating:" >&2
                echo "$line" >&2
                echo "to" >&2
                echo "$linetoadd" >&2
                line="$linetoadd"
                changed=true
            else
                echo "Crontab already contains genmon start script:" >&2
                echo "$line" >&2
            fi
        fi
        printf '%s\n' "$line"
    done < "$current" > "$updated"

    if [ "$found" = false ]; then
        echo "Updating crontab..."
        echo "adding < $linetoadd > to crontab"
        echo "$linetoadd" >> "$updated"
        changed=true
    fi
    if [ "$changed" = true ]; then
        as_root crontab "$updated"
    fi
    rm -f "$current" "$updated"
}

#-------------------------------------------------------------------------------
# archive log files
function archivelogs() {

    echo "Archive log files from $log_path ..."
    cd "$genmondir" || return 1
    as_genmon rm -r genmon_logs
    as_genmon rm genmon_logs.tar.gz
    mkdir genmon_logs
    as_genmon cp "$log_path"genmon.log ./genmon_logs
    as_genmon cp "$log_path"genserv.log ./genmon_logs
    as_genmon cp "$log_path"mymail.log ./genmon_logs
    as_genmon cp "$log_path"myserial.log ./genmon_logs
    as_genmon cp "$log_path"mymodbus.log ./genmon_logs
    as_genmon cp "$log_path"gengpio.log ./genmon_logs
    as_genmon cp "$log_path"gengpioin.log ./genmon_logs
    as_genmon cp "$log_path"gensms.log ./genmon_logs
    as_genmon cp "$log_path"gensms_modem.log ./genmon_logs
    as_genmon cp "$log_path"genmqtt.log ./genmon_logs
    as_genmon cp "$log_path"genmqttin.log ./genmon_logs
    as_genmon cp "$log_path"genpushover.log ./genmon_logs
    as_genmon cp "$log_path"gensyslog.log ./genmon_logs
    as_genmon cp "$log_path"genloader.log ./genmon_logs
    as_genmon cp "$log_path"myserialtcp.log ./genmon_logs
    as_genmon cp "$log_path"genlog.log ./genmon_logs
    as_genmon cp "$log_path"genslack.log ./genmon_logs
    as_genmon cp "$log_path"gencallmebot.log ./genmon_logs
    as_genmon cp "$log_path"genexercise.log ./genmon_logs
    as_genmon cp "$log_path"genemail2sms.log ./genmon_logs
    as_genmon cp "$log_path"gencentriconnect.log ./genmon_logs
    as_genmon cp "$log_path"genhomeassistant.log ./genmon_logs
    as_genmon cp "$log_path"gentankutil.log ./genmon_logs
    as_genmon cp "$log_path"genalexa.log ./genmon_logs
    as_genmon cp "$log_path"gensnmp.log ./genmon_logs
    as_genmon cp "$log_path"gentemp.log ./genmon_logs
    as_genmon cp "$log_path"gentankdiy.log ./genmon_logs
    as_genmon cp "$log_path"gengpioledblink.log ./genmon_logs
    as_genmon cp "$log_path"gencthat.log ./genmon_logs
    as_genmon cp "$log_path"genmopeka.log ./genmon_logs
    as_genmon cp "$log_path"gencustomgpio.log ./genmon_logs
    as_genmon cp "$log_path"gensms_voip.log ./genmon_logs
    as_genmon cp "$log_path"genneevo.log ./genmon_logs
    as_genmon cp "$log_path"genhalink.log ./genmon_logs
    as_genmon cp "$log_path"genhubitat.log ./genmon_logs
    # the programs' console output (genloader.py), if any
    for console_log in "$log_path"*_console.log "$log_path"*_console.log.1; do
      [ -s "$console_log" ] && as_genmon cp "$console_log" ./genmon_logs
    done

    tar -zcvf genmon_logs.tar.gz genmon_logs/
    as_genmon rm -r genmon_logs
    echo "Done."
}
#-------------------------------------------------------------------------------
# restore genmon
function restoregenmon() {

    echo "Restore genmon..."
    echo "Restore source: $restore_file"
    echo "Restore destination: $config_path"
    cd "$genmondir" || return 1

    current_time=$(date '+%Y-%m-%d:%H:%M:%S')
    
    RESTORE_HISTORY="$config_path"restore.txt
    if [ ! -f "$RESTORE_HISTORY" ]; then
      echo "$RESTORE_HISTORY does not exist. Creating.."
      as_genmon touch "$RESTORE_HISTORY"
    fi
    printf '%s\n' "$config_path" "$restore_file" "$current_time" | as_genmon tee -a "$RESTORE_HISTORY" > /dev/null

    base_filename="${restore_file##*/}"

    echo "$base_filename"


    # echo copy restore archive to a temp folder
    if [[ -d temp_restore ]]; then
      echo removing temp_restore
      as_genmon rm -r temp_restore
    fi

    mkdir temp_restore 
    as_genmon mv "$restore_file" ./temp_restore
    cd temp_restore || return 1
    as_genmon tar -xzf "$base_filename"
    # only files and folders are restored: a link copied to the config folder
    # would make genmon write its settings to the file the link points to
    links=$(as_genmon find ./genmon_backup ! -type f ! -type d)
    if [[ -n "$links" ]]; then
      echo "ERROR: the backup contains links or special files, nothing was restored:"
      echo "$links"
      cd ..
      as_genmon rm -r temp_restore
      return 1
    fi
    as_genmon cp -r ./genmon_backup/* "$config_path"
    cd ..
    as_genmon rm -r temp_restore
}
#-------------------------------------------------------------------------------
# backup genmon
function backupgenmon() {

    echo "Backup genmon..."
    cd "$genmondir" || return 1
    as_genmon rm -r genmon_backup
    as_genmon rm genmon_backup.tar.gz
    mkdir genmon_backup

    as_genmon cp -r "$config_path"*  ./genmon_backup
    # PIDs of running programs, not settings
    as_genmon rm -f ./genmon_backup/genloader.pids
    as_genmon tar -zcvf genmon_backup.tar.gz genmon_backup/
    as_genmon rm -r genmon_backup
    echo "Done."
}
#-------------------------------------------------------------------------------
# git in genmon's folder. Run as root (e.g. an update from the web page) in a
# folder owned by another user, git refuses to work ("dubious ownership")
# unless the folder is in safe.directory. Given here for this command only, so
# nothing is written to root's git config, and it works without $HOME (the
# systemd service does not set it).
function genmongit() {
  git -c safe.directory='*' "$@"
}
#-------------------------------------------------------------------------------
function githubhash(){
  cd "$genmondir" || return 1
  genmongit rev-parse --short HEAD
}
#-------------------------------------------------------------------------------
# update genmon from the github repository
# this function assumes you have downloaded the project from github
function updategenmon() {

    echo "Updating genmon..."
    cd "$genmondir" || return 1
    current_time=$(date '+%Y-%m-%d:%H:%M:%S')
    
    UPDATE_HISTORY="$config_path"update.txt
    if [ ! -f "$UPDATE_HISTORY" ]; then
      echo "$UPDATE_HISTORY does not exist. Creating.."
      as_genmon touch "$UPDATE_HISTORY"
    fi

    genmongit fetch origin
    checknewpythonversion
    genmongit reset --hard origin/master
    as_genmon chmod 775 "$genmondir/startgenmon.sh"
    as_genmon chmod 775 "$genmondir/genmonmaint.sh"
    as_genmon chown -R "$(stat -c "%U" "$genmondir")" "$genmondir"
    as_genmon chgrp -R "$(stat -c "%G" "$genmondir")" "$genmondir"

    printf '%s\n' "$current_time" | as_genmon tee -a "$UPDATE_HISTORY" > /dev/null
    echo "Done."
}

#-------------------------------------------------------------------------------
function printhelp() {

  echo ""
  echo "Usage: "
  echo ""
  echo "    genmonmaint.sh <options>"
  echo ""
  echo "Options:"
  echo ""
  echo "  -i           Install genmon and required libraries"
  echo "  -b           Backup genmon configuration"
  echo "  -t           Specify full path of the backup to restore"
  echo "  -r           Refresh (update) required libraries"
  echo "  -d           Install the libraries the enabled add-ons need"
  echo "  -S on|user|off  Start genmon at boot with a systemd service (on), with a"
  echo "               service that runs genmon as the user genmon (user), or from crontab (off)"
  echo "  -u           Update genmon to the latest version"
  echo "  -v           Display github hash for current source tree"
  echo "  -C           Remove *.pyc files (clean pre-compiled python files)"
  echo "  -n           Do not prompt for Y/N, assume yes"
  echo "  -c           Specify full path to config file directory (trailing slash optional)"
  echo "  -s           Just copy conf files"
  echo "  -l           Specify the full path of the log directory to archive (trailing slash optional)"
  echo "  -f           Update OS software and apt repository flags if needed"
  echo "  -h           Display help"
  echo ""
}

#-------------------------------------------------------------------------------
# main entry

while getopts ":hfbt:irduvnc:Csl:S:" opt; do
  #echo $OPTARG
  case ${opt} in
    h )
      printhelp
      exit 0
      ;;
    f )
      update_os=true
      ;;
    c )
      config_path=$OPTARG
      linetoadd="$linetoadd -c $OPTARG"
      ;;
    C )
      cleanpython_opt=true
      ;;
    l )
      log_path=$OPTARG
      log_opt=true
      ;;
    s )
      copyfiles_opt=true
      ;;
    b )
      backup_opt=true
      ;;
    t )
      restore_opt=true
      restore_file=$OPTARG
      ;;
    i )
      install_opt=true
      ;;
    r )
      refresh_opt=true
      ;;
    d )
      addonlibraries_opt=true
      ;;
    S )
      service_opt=$OPTARG
      if [ "$service_opt" != "on" ] && [ "$service_opt" != "off" ] && [ "$service_opt" != "user" ]; then
        echo "Invalid value for -S: $OPTARG (on, user or off)" 1>&2
        exit 1
      fi
      ;;
    v ) 
      githubhash
      exit 0
      ;;
    u )
      update_opt=true
      ;;
    n )
      noprompt_opt=true
      ;;
    \? )
      echo ""
      echo "Invalid Option: -$OPTARG" 1>&2
      printhelp
      exit 1
      ;;
    : )
      echo ""
      echo "Option -$OPTARG needs a value" 1>&2
      printhelp
      exit 1
      ;;
  esac
done
shift $((OPTIND -1))
# every action is an option: a word such as "restart" (startgenmon.sh) would
# otherwise be ignored and nothing done
if [ $# -gt 0 ]; then
  echo ""
  echo "Unknown argument: $1 (genmonmaint.sh only takes options, use startgenmon.sh to start, stop or restart genmon)" 1>&2
  printhelp
  exit 1
fi

# -c and -l work with or without a trailing slash (the paths below are
# built as folder + file name)
[[ "$config_path" != */ ]] && config_path="$config_path/"
[[ "$log_path" != */ ]] && log_path="$log_path/"
# genmon's own user, if this copy runs as one (-S user)
genmon_user=$(serviceuser "$config_path")

echo ""
if [ "$update_os" = true ] ; then
   as_root apt-get --allow-releaseinfo-change update && as_root apt-get upgrade
fi

check_os
checkpython
checkmanagedpackages
if [ "$install_opt" = true ] || [ "$update_opt" = true ] ; then
  checkpythonversion
fi

if [ "$install_opt" = true ] ; then
  if [ "$noprompt_opt" = true ] ; then
    env_activate
    installgenmon "noprompt"
    env_deactivate
    updatecrontab
  else
    read -n 1 -s -r -p "$installnotice"
    echo ""
    # install libraries
    env_activate
    installgenmon  "prompt"
    env_deactivate
    # update crontab
    read -r -p "Start genmon on boot? (y/n)?" choice
    case "$choice" in
      y|Y ) echo "Updating crontab...."
        updatecrontab
        ;; # yes choice
      n|N ) echo "Not updating crontab."
        ;; # no choice
      *)
        echo "Invalid choice, not updating crontab.."
        ;;  # default choice
    esac
  fi
fi

if [ "$cleanpython_opt" = true ] ; then
  env_activate
  cleanpython
  env_deactivate
fi

if [ "$backup_opt" = true ] ; then
  backupgenmon
fi

if [ "$restore_opt" = true ] ; then
  # an error status lets genserv report that the restore failed
  restoregenmon || exit 1
fi
if [ "$log_opt" = true ] ; then
  archivelogs
fi

if [ "$refresh_opt" = true ] ; then
  env_activate
  updatelibraries
  env_deactivate
fi

if [ "$addonlibraries_opt" = true ] ; then
  # an error status if a library could not be installed
  installaddonlibraries || exit 1
fi

if [ "$update_opt" = true ] ; then

  if [ "$noprompt_opt" = true ] ; then
    updategenmon
  else
    read -r -p "$updatenotice" choice
    case "$choice" in
      y|Y ) updategenmon
        ;; # yes choice
      * ) echo "Not updating genmon"
        ;; # no choice
    esac
  fi
fi
if [ "$service_opt" = "on" ] ; then
  installservice || exit 1
elif [ "$service_opt" = "user" ] ; then
  installservice user || exit 1
elif [ "$service_opt" = "off" ] ; then
  removeservice || exit 1
fi

if [ "$copyfiles_opt" = true ] ; then
  copyconffiles
fi



exit 0

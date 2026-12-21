#!/usr/bin/env python3
# -------------------------------------------------------------------------------
#    FILE: test_config_paths.py
# PURPOSE: The config folder (-c) and log folder (-l) work with or without a
#          trailing slash, and with spaces in the folder names:
#            - genmonmaint.sh backup, restore and log archive
#            - startgenmon.sh passing -c to genloader.py
#          the optional systemd service (genmonmaint.sh -S on|off, and
#          startgenmon.sh using it when installed for that config folder),
#          and genmonmaint.sh stops an install or update on Python older
#          than MIN_PYTHON in genmonlib/program_defaults.py, or an update to a version that
#          needs a newer Python (startgenmon.sh still accepts the old -p
#          option).
#            - genmon.py: the files sent with "sendlogfiles"
#            - genloader.py: moving old config files (OneTimeMaint)
#            - genserv.py: running the scripts (backup / restore from the web
#              page)
#
#          The shell scripts run in a temporary copy of the genmon folder, with
#          fake sudo, python3, apt-get, git, systemctl, systemd-escape,
#          realpath and crontab first on the PATH: nothing is installed and
#          nothing runs as root.
#
#   USAGE: from the root of the repository:
#              python3 -m unittest discover -s tests
#          or only these tests:
#              python3 -m unittest tests.test_config_paths
#
# -------------------------------------------------------------------------------

import logging
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import types
import unittest
from unittest import mock

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_DIR)

FAKE_COMMANDS = {
    # run the command as this user; each call is recorded (with its -u user)
    # in GENMON_TEST_SUDO_LOG if set
    "sudo": '#!/bin/bash\n'
            '[ -n "$GENMON_TEST_SUDO_LOG" ] && echo "$*" >> "$GENMON_TEST_SUDO_LOG"\n'
            'if [ "$1" = "-u" ]; then\n'
            '  shift 2\n'
            '  # genmon\'s user can not reach a folder (a private home folder)\n'
            '  if [ -n "$GENMON_TEST_UNREACHABLE" ] && [ "$1" = "test" ]; then exit 1; fi\n'
            'fi\n'
            'exec "$@"\n',
    # -S user: the user genmon exists if GENMON_TEST_USER_EXISTS is set; the
    # groups dialout and gpio exist; useradd, usermod and chown are recorded
    # in GENMON_TEST_USER_LOG; visudo too, and fails if GENMON_TEST_VISUDO_FAIL
    "id": '#!/bin/bash\n'
          'if [ "$1" = "-un" ]; then exec "$GENMON_TEST_REAL_PYTHON" -c \'import getpass; print(getpass.getuser())\'; fi\n'
          '[ -n "$GENMON_TEST_USER_EXISTS" ]\n',
    "getent": '#!/bin/bash\n[ "$1" = group ] && { [ "$2" = dialout ] || [ "$2" = gpio ]; }\n',
    "useradd": '#!/bin/bash\necho "useradd $*" >> "$GENMON_TEST_USER_LOG"\n',
    "usermod": '#!/bin/bash\necho "usermod $*" >> "$GENMON_TEST_USER_LOG"\n',
    "chown": '#!/bin/bash\necho "chown $*" >> "$GENMON_TEST_USER_LOG"\n',
    "visudo": '#!/bin/bash\necho "visudo $*" >> "$GENMON_TEST_USER_LOG"\n[ -z "$GENMON_TEST_VISUDO_FAIL" ]\n',
    # A Python of version GENMON_TEST_PYTHON_VERSION (3.11.2, or 3.7.3 with
    # GENMON_TEST_OLD_PYTHON set). The scripts ask python3 for its version (to
    # find a managed Python install); 0.0 is never one. The version check
    # (sys.exit) runs in the real Python with sys.version_info set to that
    # version. A script run with it is recorded.
    "python3": '#!/bin/bash\n'
               'VERSION="${GENMON_TEST_PYTHON_VERSION:-3.11.2}"\n'
               '[ -n "$GENMON_TEST_OLD_PYTHON" ] && VERSION=3.7.3\n'
               'if [ "$1" = "-V" ]; then echo "Python $VERSION"; exit 0; fi\n'
               'if [ "$1" = "-c" ]; then\n'
               '  case "$2" in *sys.exit*)\n'
               '    exec "$GENMON_TEST_REAL_PYTHON" -c \'import sys; v, code = sys.argv[1:3]; '
               'sys.argv = ["-c"] + sys.argv[3:]; '
               'sys.version_info = tuple(int(n) for n in v.split(".")); exec(code)\' '
               '"$VERSION" "$2" "${@:3}";;\n'
               '  esac\n'
               '  echo 0; exit 0\n'
               'fi\n'
               'printf "%s\\n" "$@" > "$GENMON_TEST_RECORD"\n',
    "apt-get": '#!/bin/bash\necho "APT-GET $*"\n',
    # systemd: systemctl is recorded (and fails for a command containing
    # GENMON_TEST_SYSTEMCTL_FAIL); systemd-escape --path as systemd does it
    "systemctl": '#!/bin/bash\n'
                 'echo "SYSTEMCTL $*"\n'
                 'echo "$*" >> "$GENMON_TEST_SYSTEMCTL_LOG"\n'
                 'if [ -n "$GENMON_TEST_SYSTEMCTL_FAIL" ] && [[ "$*" == *"$GENMON_TEST_SYSTEMCTL_FAIL"* ]]; then exit 1; fi\n',
    "systemd-escape": '#!/bin/bash\n'
                      'exec "$GENMON_TEST_REAL_PYTHON" -c \'import sys; '
                      'p = sys.argv[-1].strip("/"); '
                      'print(p.replace("-", "\\\\x2d").replace(" ", "\\\\x20").replace("/", "-"))\' "$@"\n',
    # realpath -m (macOS realpath has no -m)
    "realpath": '#!/bin/bash\n'
                'exec "$GENMON_TEST_REAL_PYTHON" -c \'import os, sys; print(os.path.realpath(sys.argv[-1]))\' "$@"\n',
    # root's crontab, in the file GENMON_TEST_CRONTAB
    "crontab": '#!/bin/bash\n'
               'if [ "$1" = "-l" ]; then\n'
               '  [ -f "$GENMON_TEST_CRONTAB" ] || { echo "no crontab for root" >&2; exit 1; }\n'
               '  cat "$GENMON_TEST_CRONTAB"\n'
               'else\n'
               '  cp "$1" "$GENMON_TEST_CRONTAB"\n'
               'fi\n',
    # "git show origin/master:genmonlib/program_defaults.py" prints
    # GENMON_TEST_NEW_DEFAULTS, that file of the version an update would install
    "git": '#!/bin/bash\n'
           'echo "GIT $*"\n'
           'while [ "$1" = "-c" ]; do shift 2; done\n'
           'if [ "$1" = "show" ] && [ -n "$GENMON_TEST_NEW_DEFAULTS" ]; then cat "$GENMON_TEST_NEW_DEFAULTS"; fi\n',
}


# genmonmaint.sh runs git with safe.directory for that command only: run as
# root in a folder owned by another user, git refuses to work without it, and
# the systemd service has no $HOME for a global git config
GIT = "GIT -c safe.directory=* "


@unittest.skipUnless(shutil.which("bash") and shutil.which("tar"), "needs bash and tar")
class ShellScriptTests(unittest.TestCase):

    def setUp(self):
        # the real path (on macOS /var is a link to /private/var)
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="genmon paths "))
        self.addCleanup(shutil.rmtree, self.root)
        self.genmon = self.path("gen mon")
        os.mkdir(self.genmon)
        for script in ["genmonmaint.sh", "startgenmon.sh"]:
            shutil.copy(os.path.join(REPO_DIR, script), self.genmon)
        shutil.copytree(os.path.join(REPO_DIR, "systemd"), os.path.join(self.genmon, "systemd"))
        # genmonmaint.sh reads MIN_PYTHON in genmonlib/program_defaults.py
        os.mkdir(os.path.join(self.genmon, "genmonlib"))
        shutil.copy(os.path.join(REPO_DIR, "genmonlib", "program_defaults.py"),
                    os.path.join(self.genmon, "genmonlib"))
        bin_dir = self.path("bin")
        os.mkdir(bin_dir)
        for name, text in FAKE_COMMANDS.items():
            with open(os.path.join(bin_dir, name), "w") as f:
                f.write(text)
            os.chmod(os.path.join(bin_dir, name), 0o755)
        self.record = self.path("record.txt")
        self.systemd_dir = self.path("systemd system")
        os.mkdir(self.systemd_dir)
        self.systemctl_log = self.path("systemctl.txt")
        self.crontab = self.path("crontab.txt")
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        GENMON_TEST_RECORD=self.record, GENMON_TEST_REAL_PYTHON=sys.executable,
                        GENMON_SYSTEMD_DIR=self.systemd_dir, GENMON_TEST_SYSTEMCTL_LOG=self.systemctl_log,
                        GENMON_TEST_CRONTAB=self.crontab, GENMON_SUDOERS_DIR=self.path("sudoers.d"),
                        GENMON_TEST_USER_LOG=self.path("user.txt"),
                        GENMON_SERVICE_LOG_FOLDER=self.path("log", "genmon") + "/")

    def path(self, *names):
        return os.path.join(self.root, *names)

    def run_script(self, *args, env=None, returncode=False):
        result = subprocess.run(["bash", args[0]] + list(args[1:]), cwd=self.genmon, env=env or self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                timeout=60, stdin=subprocess.DEVNULL)
        if returncode:
            return result.returncode, result.stdout
        return result.stdout

    def config_folder(self, name):
        folder = self.path(name)
        os.mkdir(folder)
        with open(os.path.join(folder, "genmon.conf"), "w") as f:
            f.write("[GenMon]\nsitename = Test\n")
        return folder

    def test_backup_and_restore(self):
        for slash in ["", "/"]:
            with self.subTest(slash=slash or "no slash"):
                config = self.config_folder("etc genmon" + slash.replace("/", " s"))
                self.run_script("genmonmaint.sh", "-b", "-c", config + slash)
                archive = os.path.join(self.genmon, "genmon_backup.tar.gz")
                with tarfile.open(archive) as tar:
                    # the files, not the folder (genmon_backup/genmon/...)
                    self.assertIn("genmon_backup/genmon.conf", tar.getnames())

                backup = self.path("my backup.tar.gz")
                shutil.move(archive, backup)
                restored = self.path("restored conf" + slash.replace("/", " s"))
                os.mkdir(restored)
                self.run_script("genmonmaint.sh", "-t", backup, "-c", restored + slash)
                self.assertTrue(os.path.isfile(os.path.join(restored, "genmon.conf")))
                # the restore history, in the config folder
                with open(os.path.join(restored, "restore.txt")) as f:
                    self.assertEqual(f.read().splitlines()[1], backup)

    def test_archive_logs(self):
        logs = self.path("log files")
        os.mkdir(logs)
        with open(os.path.join(logs, "genmon.log"), "w") as f:
            f.write("log\n")
        # the console logs genloader makes, only when not empty
        for name, text in [("genserv_console.log", "Traceback\n"), ("genserv_console.log.1", "old\n"),
                           ("genslack_console.log", "")]:
            with open(os.path.join(logs, name), "w") as f:
                f.write(text)
        self.run_script("genmonmaint.sh", "-l", logs)  # no trailing slash
        with tarfile.open(os.path.join(self.genmon, "genmon_logs.tar.gz")) as tar:
            names = tar.getnames()
        self.assertIn("genmon_logs/genmon.log", names)
        self.assertIn("genmon_logs/genserv_console.log", names)
        self.assertIn("genmon_logs/genserv_console.log.1", names)
        self.assertNotIn("genmon_logs/genslack_console.log", names)

    def test_start_passes_the_config_folder(self):
        # one argument, even with a space in it
        config = self.path("etc genmon")
        self.run_script("startgenmon.sh", "start", "-c", config)
        with open(self.record) as f:
            self.assertEqual(f.read().splitlines(),
                             [os.path.join(self.genmon, "genloader.py"), "-s", "-c", config])
        os.remove(self.record)
        self.run_script("startgenmon.sh", "stop")
        with open(self.record) as f:
            self.assertEqual(f.read().splitlines(), [os.path.join(self.genmon, "genloader.py"), "-x"])

    def test_start_ignores_the_old_python_option(self):
        # older installs have "start -p 3" in the crontab entry
        config = self.path("etc genmon")
        self.run_script("startgenmon.sh", "start", "-p", "3", "-c", config)
        with open(self.record) as f:
            self.assertEqual(f.read().splitlines(),
                             [os.path.join(self.genmon, "genloader.py"), "-s", "-c", config])

    def test_old_python_stops_install_and_update(self):
        old = dict(self.env, GENMON_TEST_OLD_PYTHON="1")
        config = self.config_folder("etc genmon")
        for option in ["-i", "-u"]:
            with self.subTest(option=option):
                code, output = self.run_script("genmonmaint.sh", option, "-n", "-c", config,
                                               env=old, returncode=True)
                self.assertEqual(code, 1)
                self.assertIn("ERROR: Genmon requires Python 3.9 or later. This system has Python 3.7.3.", output)
                self.assertNotIn("APT-GET", output)  # nothing installed
                self.assertNotIn("GIT", output)      # not updated

    def test_old_python_still_backs_up(self):
        # a backup is needed before upgrading the operating system
        old = dict(self.env, GENMON_TEST_OLD_PYTHON="1")
        config = self.config_folder("etc genmon")
        code, output = self.run_script("genmonmaint.sh", "-b", "-c", config, env=old, returncode=True)
        self.assertEqual(code, 0, output)
        self.assertNotIn("requires Python", output)
        self.assertTrue(os.path.isfile(os.path.join(self.genmon, "genmon_backup.tar.gz")))

    def test_update_runs_on_a_supported_python(self):
        config = self.config_folder("etc genmon")
        code, output = self.run_script("genmonmaint.sh", "-u", "-n", "-c", config, returncode=True)
        self.assertNotIn("requires Python", output)
        self.assertIn(GIT + "reset --hard origin/master", output)

    def test_install_add_on_libraries(self):
        # -d runs genloader.py -d with the config folder
        config = self.config_folder("etc genmon")
        code, output = self.run_script("genmonmaint.sh", "-d", "-c", config, returncode=True)
        self.assertEqual(code, 0, output)
        self.assertIn("Installing the libraries for the enabled add-ons", output)
        with open(self.record) as f:
            self.assertEqual(f.read().splitlines(),
                             [os.path.join(self.genmon, "genloader.py"), "-d", "-c",
                              config.rstrip("/") + "/"])

    # ---- genmon as root or as its own user (as_genmon / as_root) ------------
    def user_mode(self, user):
        # a copy of genmon whose service runs it as user (-S user)
        config, service = self.service_config()
        dropin = os.path.join(self.systemd_dir, service + ".d")
        os.mkdir(dropin)
        with open(os.path.join(dropin, "genmon.conf"), "w") as f:
            f.write("[Service]\nEnvironment=\"GENMON_DIR=" + self.genmon + "\"\nUser=" + user + "\n")
        return config

    def sudo_calls(self):
        return self.read_lines(self.path("sudo.txt"))

    def sudo_env(self):
        return dict(self.env, GENMON_TEST_SUDO_LOG=self.path("sudo.txt"))

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "runs as a user")
    def test_root_mode_uses_sudo(self):
        # genmon runs as root (no service user): as before, both kinds of
        # command use sudo when the script is not run as root
        config = self.config_folder("conf")
        code, output = self.run_script("genmonmaint.sh", "-b", "-f", "-c", config, env=self.sudo_env(),
                                       returncode=True)
        self.assertEqual(code, 0, output)
        self.assertTrue(os.path.isfile(os.path.join(self.genmon, "genmon_backup.tar.gz")), output)
        calls = self.sudo_calls()
        self.assertIn("apt-get upgrade", calls)
        self.assertIn("cp -r " + config + "/genmon.conf ./genmon_backup", calls)
        self.assertFalse([c for c in calls if c.startswith("-u ")], calls)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "runs as a user")
    def test_user_mode_as_genmon_user(self):
        # run as genmon's own user (an update from the web page): its own
        # files without sudo, and what needs root stops with what to run
        import getpass
        config = self.user_mode(getpass.getuser())
        code, output = self.run_script("genmonmaint.sh", "-b", "-c", config, env=self.sudo_env(),
                                       returncode=True)
        self.assertEqual(code, 0, output)
        self.assertTrue(os.path.isfile(os.path.join(self.genmon, "genmon_backup.tar.gz")), output)
        self.assertEqual(self.sudo_calls(), [])
        code, output = self.run_script("genmonmaint.sh", "-f", "-c", config, env=self.sudo_env(),
                                       returncode=True)
        self.assertIn("ERROR: this needs root (apt-get): run as an administrator: sudo bash "
                      + os.path.join(self.genmon, "genmonmaint.sh") + " -f -c " + config, output)
        self.assertNotIn("APT-GET", output)
        self.assertEqual(self.sudo_calls(), [])

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "runs as a user")
    def test_user_mode_as_administrator(self):
        # run by another user (an administrator with sudo): genmon's files are
        # changed as genmon's user, so they stay its own; root commands use sudo
        config = self.user_mode("genmontest")
        code, output = self.run_script("genmonmaint.sh", "-b", "-f", "-c", config, env=self.sudo_env(),
                                       returncode=True)
        self.assertEqual(code, 0, output)
        calls = self.sudo_calls()
        self.assertIn("-u genmontest cp -r " + config + "/genmon.conf ./genmon_backup", calls)
        self.assertIn("apt-get upgrade", calls)
        self.assertFalse([c for c in calls if "apt-get" in c and c.startswith("-u ")], calls)

    # ---- the systemd service (genmonmaint.sh -S, startgenmon.sh) -------------
    def service_config(self):
        # a config folder without spaces: crontab lines can not have them
        folder = os.path.realpath(tempfile.mkdtemp(prefix="genmon_service_"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        with open(os.path.join(folder, "genmon.conf"), "w") as f:
            f.write("[GenMon]\nsitename = Test\n")
        name = folder.strip("/").replace("-", "\\x2d").replace("/", "-")
        return folder, "genmon@" + name + ".service"

    def crontab_line(self, config):
        line = "@reboot sleep 30 && /bin/bash " + os.path.join(self.genmon, "startgenmon.sh") + " start"
        return line + (" -c " + config if config else "")

    def write_crontab(self, lines):
        with open(self.crontab, "w") as f:
            f.write("\n".join(lines) + "\n")

    def read_lines(self, path):
        if not os.path.isfile(path):
            return []
        with open(path) as f:
            return f.read().splitlines()

    def service_on(self):
        # -S on for a copy started from crontab, checked
        config, service = self.service_config()
        other = [self.crontab_line("/other/genmon"),           # another copy of genmon
                 "# " + self.crontab_line(config),             # a comment
                 "0 3 * * * /usr/local/bin/backup.sh"]
        self.write_crontab([self.crontab_line(config)] + other)
        code, output = self.run_script("genmonmaint.sh", "-S", "on", "-c", config, returncode=True)
        self.assertEqual(code, 0, output)
        # stopped first (it was started from crontab), then the service
        with open(self.record) as f:
            self.assertEqual(f.read().splitlines(),
                             [os.path.join(self.genmon, "genloader.py"), "-x", "-c", config + "/"])
        self.assertEqual(self.read_lines(self.systemctl_log), ["daemon-reload", "enable --now " + service])
        with open(os.path.join(self.systemd_dir, "genmon@.service")) as f, \
                open(os.path.join(REPO_DIR, "systemd", "genmon@.service")) as template:
            self.assertEqual(f.read(), template.read())
        with open(os.path.join(self.systemd_dir, service + ".d", "genmon.conf")) as f:
            settings = f.read()
        self.assertIn('Environment="GENMON_DIR=' + self.genmon + '" "GENMON_PYTHON='
                      + self.path("bin", "python3") + '"', settings)
        self.assertIn("WorkingDirectory=" + self.genmon + "\n", settings)
        # only this copy's crontab line is removed
        self.assertEqual(self.read_lines(self.crontab), other)
        self.assertIn("systemctl status " + service, output)
        return config, service

    def test_service_on(self):
        self.service_on()

    def test_startgenmon_uses_the_service(self):
        config, service = self.service_on()
        os.remove(self.systemctl_log)
        os.remove(self.record)
        for action in ["start", "stop", "restart"]:
            self.run_script("startgenmon.sh", action, "-c", config + "/")   # trailing slash, same service
        self.run_script("startgenmon.sh", "hardstop", "-c", config)
        self.assertEqual(self.read_lines(self.systemctl_log),
                         ["start " + service, "stop " + service, "restart " + service,
                          "kill --signal=SIGKILL " + service, "stop " + service])
        self.assertFalse(os.path.exists(self.record))     # genloader not run
        # another copy of genmon, without a service, is not affected
        other = self.config_folder("other copy")
        self.run_script("startgenmon.sh", "restart", "-c", other)
        with open(self.record) as f:
            self.assertEqual(f.read().splitlines(),
                             [os.path.join(self.genmon, "genloader.py"), "-r", "-c", other])

    def test_service_off(self):
        config, service = self.service_on()
        os.remove(self.systemctl_log)
        code, output = self.run_script("genmonmaint.sh", "-S", "off", "-c", config, returncode=True)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.read_lines(self.systemctl_log), ["disable --now " + service, "daemon-reload"])
        self.assertFalse(os.path.exists(os.path.join(self.systemd_dir, service + ".d")))
        self.assertFalse(os.path.exists(os.path.join(self.systemd_dir, "genmon@.service")))
        # the crontab line is back, and genmon started the old way
        self.assertEqual(self.read_lines(self.crontab)[-1], self.crontab_line(config))
        with open(self.record) as f:
            self.assertEqual(f.read().splitlines(),
                             [os.path.join(self.genmon, "genloader.py"), "-s", "-c", config + "/"])
        # once is enough
        code, output = self.run_script("genmonmaint.sh", "-S", "off", "-c", config, returncode=True)
        self.assertEqual(code, 0, output)
        self.assertIn("No genmon systemd service is installed", output)

    # ---- -S user: genmon as a user of its own --------------------------------
    def user_config(self):
        # a copy started from crontab, with genmon's Python environment; the
        # config folder has a "-" (\x2d in the service name)
        config, _ = self.service_config()
        config = os.path.join(config, "genmon-conf")
        os.mkdir(config)
        with open(os.path.join(config, "genmon.conf"), "w") as f:
            f.write("[GenMon]\nsitename = Test\n")
        with open(os.path.join(config, "genlog.conf"), "w") as f:
            f.write("[genlog]\nfilename = /home/pi/genmon/LogFile.csv\n")
        os.makedirs(os.path.join(self.genmon, "genenv", "bin"))
        shutil.copy(self.path("bin", "python3"), os.path.join(self.genmon, "genenv", "bin", "python"))
        self.write_crontab([self.crontab_line(config), "0 3 * * * /usr/local/bin/backup.sh"])
        service = "genmon@" + config.strip("/").replace("-", "\\x2d").replace("/", "-") + ".service"
        return config, service

    def sudoers_path(self, service):
        name = service[:-len(".service")]
        return self.path("sudoers.d", "".join(c if c.isalnum() or c in "_-" else "_" for c in name))

    def assert_unchanged(self, config, service):
        self.assertEqual(self.read_lines(self.crontab)[0], self.crontab_line(config))
        self.assertFalse(os.path.exists(os.path.join(self.systemd_dir, service + ".d")))
        self.assertFalse(os.path.exists(self.path("sudoers.d")))
        self.assertFalse([c for c in self.read_lines(self.path("user.txt")) if c.startswith("chown")])

    def test_service_user(self):
        config, service = self.user_config()
        code, output = self.run_script("genmonmaint.sh", "-S", "user", "-c", config, returncode=True)
        self.assertEqual(code, 0, output)
        logs = self.path("log", "genmon") + "/"
        # the user made, in the groups that exist; genmon's folders given to it
        self.assertEqual(self.read_lines(self.path("user.txt"))[:4], [
            "useradd --system --user-group --create-home --home-dir /var/lib/genmon --shell /usr/sbin/nologin genmon",
            "usermod -aG dialout genmon", "usermod -aG gpio genmon",
            "chown -R genmon:genmon " + self.genmon + " " + config + "/ " + logs])
        self.assertTrue(os.path.isdir(logs))
        # the logs moved from /var/log/ (not set) to a folder of their own
        with open(os.path.join(config, "genmon.conf")) as f:
            self.assertEqual(f.read(), "[GenMon]\nloglocation = " + logs + "\nsitename = Test\n")
        with open(os.path.join(self.systemd_dir, service + ".d", "genmon.conf")) as f:
            settings = f.read().splitlines()
        self.assertIn('Environment="GENMON_DIR=' + self.genmon + '" "GENMON_PYTHON='
                      + os.path.join(self.genmon, "genenv", "bin", "python") + '"', settings)
        for line in ["User=genmon", "Group=genmon", "AmbientCapabilities=CAP_NET_BIND_SERVICE"]:
            self.assertIn(line, settings)
        # the sudoers rule: checked, then installed read only
        sudoers = self.sudoers_path(service)
        self.assertEqual(oct(os.stat(sudoers).st_mode & 0o777), "0o440")
        with open(sudoers) as f:
            rule = f.read().splitlines()[-1]
        unit = service.replace("\\", "\\\\")
        self.assertRegex(rule, r'^genmon ALL=\(root\) NOPASSWD: \S+/reboot "", \S+/shutdown -h, ')
        for action in ["start", "stop", "restart", "kill --signal\\=SIGKILL"]:
            self.assertIn("systemctl " + action + " " + unit, rule)
        self.assertIn("\\\\x2d", rule)
        self.assertTrue([c for c in self.read_lines(self.path("user.txt")) if c.startswith("visudo -cqf ")])
        # restarted (it may run as root already); crontab line removed
        self.assertEqual(self.read_lines(self.systemctl_log), ["daemon-reload", "enable " + service, "restart " + service])
        self.assertEqual(self.read_lines(self.crontab), ["0 3 * * * /usr/local/bin/backup.sh"])
        self.assertIn("NOTE: filename in genlog.conf is /home/pi/genmon/LogFile.csv: genmon can not write there", output)
        self.assertIn("genmon now runs as the user genmon", output)
        return config, service

    def test_service_user_then_off(self):
        config, service = self.test_service_user()
        code, output = self.run_script("genmonmaint.sh", "-S", "off", "-c", config, returncode=True)
        self.assertEqual(code, 0, output)
        self.assertFalse(os.path.exists(self.sudoers_path(service)))
        self.assertFalse(os.path.exists(os.path.join(self.systemd_dir, service + ".d")))
        self.assertEqual(self.read_lines(self.crontab)[-1], self.crontab_line(config))

    def test_service_user_genmopeka(self):
        # Bluetooth for genmopeka; an existing user is not made again
        config, service = self.user_config()
        with open(os.path.join(config, "genloader.conf"), "w") as f:
            f.write("[genmopeka]\nmodule = genmopeka.py\nenable = True\n[gentemp]\nenable = False\n")
        env = dict(self.env, GENMON_TEST_USER_EXISTS="1")
        code, output = self.run_script("genmonmaint.sh", "-S", "user", "-c", config, env=env, returncode=True)
        self.assertEqual(code, 0, output)
        with open(os.path.join(self.systemd_dir, service + ".d", "genmon.conf")) as f:
            self.assertIn("AmbientCapabilities=CAP_NET_BIND_SERVICE CAP_NET_RAW CAP_NET_ADMIN\n", f.read())
        self.assertFalse([c for c in self.read_lines(self.path("user.txt")) if c.startswith("useradd")])

    def test_service_user_in_a_home_folder(self):
        # genmon in a home folder: its user can not reach it, nothing changed
        config, service = self.user_config()
        env = dict(self.env, GENMON_TEST_UNREACHABLE="1")
        code, output = self.run_script("genmonmaint.sh", "-S", "user", "-c", config, env=env, returncode=True)
        self.assertEqual(code, 1, output)
        self.assertIn("ERROR: the user genmon can not reach " + self.genmon, output)
        self.assertIn("sudo git clone https://github.com/jgyates/genmon.git /opt/genmon", output)
        self.assert_unchanged(config, service)

    def test_service_user_shared_folders(self):
        # a log folder that is not genmon's own is never given to its user;
        # and genmon's Python environment is needed
        config, service = self.user_config()
        shared = os.path.realpath(tempfile.mkdtemp(prefix="shared_logs_"))
        self.addCleanup(shutil.rmtree, shared, ignore_errors=True)
        with open(os.path.join(config, "genmon.conf"), "w") as f:
            f.write("[GenMon]\nloglocation = " + shared + "/\n")
        code, output = self.run_script("genmonmaint.sh", "-S", "user", "-c", config, returncode=True)
        self.assertEqual(code, 1, output)
        self.assertIn("is not a folder of genmon's own", output)
        self.assert_unchanged(config, service)
        shutil.rmtree(os.path.join(self.genmon, "genenv"))
        code, output = self.run_script("genmonmaint.sh", "-S", "user", "-c", config, returncode=True)
        self.assertEqual(code, 1, output)
        self.assertIn("ERROR: -S user needs genmon's Python environment", output)

    def test_service_user_invalid_sudoers(self):
        # visudo rejects the rule: back to crontab, no rule installed
        config, service = self.user_config()
        env = dict(self.env, GENMON_TEST_VISUDO_FAIL="1")
        code, output = self.run_script("genmonmaint.sh", "-S", "user", "-c", config, env=env, returncode=True)
        self.assertEqual(code, 1, output)
        self.assertIn("ERROR: the sudoers rule for genmon is not valid", output)
        self.assertFalse(os.path.exists(self.sudoers_path(service)))
        self.assertFalse(os.path.exists(os.path.join(self.systemd_dir, service + ".d", "genmon.conf")))
        self.assertEqual(self.read_lines(self.crontab)[0], self.crontab_line(config))

    def test_service_off_keeps_the_template_for_other_copies(self):
        config, service = self.service_on()
        other_dropin = os.path.join(self.systemd_dir, "genmon@other.service.d")
        os.mkdir(other_dropin)
        open(os.path.join(other_dropin, "genmon.conf"), "w").close()
        self.run_script("genmonmaint.sh", "-S", "off", "-c", config)
        self.assertTrue(os.path.isfile(os.path.join(self.systemd_dir, "genmon@.service")))

    def test_service_that_does_not_start(self):
        # nothing changes: no service files, the crontab line kept, genmon
        # started again the old way
        config, service = self.service_config()
        self.write_crontab([self.crontab_line(config)])
        env = dict(self.env, GENMON_TEST_SYSTEMCTL_FAIL="enable")
        code, output = self.run_script("genmonmaint.sh", "-S", "on", "-c", config, env=env, returncode=True)
        self.assertEqual(code, 1)
        self.assertIn("ERROR: the systemd service could not be started", output)
        self.assertFalse(os.path.exists(os.path.join(self.systemd_dir, service + ".d")))
        self.assertEqual(self.read_lines(self.crontab), [self.crontab_line(config)])
        with open(self.record) as f:
            self.assertEqual(f.read().splitlines(),
                             [os.path.join(self.genmon, "genloader.py"), "-s", "-c", config + "/"])

    def crontab_after_service_off(self, config, service, lines):
        # -S off adds this copy's crontab line with updatecrontab, the same as
        # an install (-i), which is too slow to run here
        dropin = os.path.join(self.systemd_dir, service + ".d")
        os.makedirs(dropin)
        open(os.path.join(dropin, "genmon.conf"), "w").close()
        self.write_crontab(lines)
        code, output = self.run_script("genmonmaint.sh", "-S", "off", "-c", config, returncode=True)
        self.assertEqual(code, 0, output)
        return self.read_lines(self.crontab), output

    def test_crontab_keeps_other_copies(self):
        # the lines of other copies of genmon are kept (an install replaced
        # the first startgenmon.sh line it found, even another copy's)
        config, service = self.service_config()
        other = [self.crontab_line("/other/genmon"),
                 self.crontab_line(None),                  # no -c: /etc/genmon
                 "0 3 * * * /usr/local/bin/backup.sh"]
        lines, output = self.crontab_after_service_off(config, service, other)
        self.assertEqual(lines, other + [self.crontab_line(config)])
        self.assertIn("adding < " + self.crontab_line(config) + " > to crontab", output)

    def test_crontab_corrects_this_copy(self):
        # this copy's line is corrected in place (an old "-p 3" here), and a
        # second line for it removed (it would start genmon twice)
        config, service = self.service_config()
        old = self.crontab_line(None).replace(" start", " start -p 3") + " -c " + config + "/"
        other = self.crontab_line("/other/genmon")
        lines, output = self.crontab_after_service_off(
            config, service, [old, other, self.crontab_line(config)])
        self.assertEqual(lines, [self.crontab_line(config), other])
        self.assertIn("Crontab has an incorrect configuration, updating:", output)
        self.assertIn("Removing a second crontab entry for this copy of genmon", output)
        # nothing to change the next time
        lines, output = self.crontab_after_service_off(config, service, lines)
        self.assertEqual(lines, [self.crontab_line(config), other])
        self.assertIn("Crontab already contains genmon start script:", output)

    def test_service_option_values(self):
        for args, message in [(["-S", "maybe"], "Invalid value for -S: maybe"),
                              (["-S"], "Option -S needs a value")]:
            with self.subTest(args=args):
                code, output = self.run_script("genmonmaint.sh", *args, returncode=True)
                self.assertEqual(code, 1)
                self.assertIn(message, output)

    def test_unknown_words_are_rejected(self):
        # a word is not an option: genmonmaint.sh used to ignore it and do
        # nothing, so "genmonmaint.sh restart" looked like it worked
        config = self.config_folder("etc genmon")
        for args in (["restart"], ["-c", config, "restart"], ["restart", "-c", config]):
            with self.subTest(args=args):
                code, output = self.run_script("genmonmaint.sh", *args, returncode=True)
                self.assertEqual(code, 1)
                self.assertIn("Unknown argument: restart", output)
                self.assertIn("use startgenmon.sh", output)
                self.assertNotIn("The operating system is", output)

    def test_no_python_2_option(self):
        code, output = self.run_script("genmonmaint.sh", "-p", "3", returncode=True)
        self.assertEqual(code, 1)
        self.assertIn("Invalid Option: -p", output)

    def test_version_check_matches_program_defaults(self):
        # genmonmaint.sh reads its minimum from MIN_PYTHON in program_defaults.py:
        # that version updates, the one before it does not (the same check
        # as an install, which runs too long here with the fake commands)
        from genmonlib.program_defaults import ProgramDefaults
        major, minor = ProgramDefaults.MIN_PYTHON
        config = self.config_folder("etc genmon")
        for version, ok in [("%d.%d.0" % (major, minor), True), ("%d.%d.9" % (major, minor - 1), False)]:
            with self.subTest(version=version):
                code, output = self.run_script("genmonmaint.sh", "-u", "-n", "-c", config, returncode=True,
                                               env=dict(self.env, GENMON_TEST_PYTHON_VERSION=version))
                self.assertEqual("requires Python" not in output, ok, output)
                if not ok:
                    self.assertEqual(code, 1)
                    self.assertIn("ERROR: Genmon requires Python %d.%d or later. "
                                  "This system has Python %s." % (major, minor, version), output)

    def new_defaults(self, minimum):
        # program_defaults.py of the version an update would install
        path = self.path("new program_defaults.py")
        with open(path, "w") as f:
            f.write("class ProgramDefaults(object):\n    MIN_PYTHON = %r\n" % (minimum,))
        return dict(self.env, GENMON_TEST_NEW_DEFAULTS=path)

    def test_update_stops_when_the_new_version_needs_a_newer_python(self):
        config = self.config_folder("etc genmon")
        code, output = self.run_script("genmonmaint.sh", "-u", "-n", "-c", config, returncode=True,
                                       env=self.new_defaults((3, 12)))
        self.assertEqual(code, 1)
        self.assertIn("ERROR: The new version of genmon requires Python 3.12 or later. "
                      "This system has Python 3.11.2. Genmon was not updated.", output)
        self.assertIn(GIT + "fetch origin", output)
        self.assertNotIn("GIT reset", output)  # nothing changed

    def test_update_to_a_version_this_python_supports(self):
        config = self.config_folder("etc genmon")
        for minimum in [(3, 9), (3, 11)]:
            with self.subTest(minimum=minimum):
                code, output = self.run_script("genmonmaint.sh", "-u", "-n", "-c", config, returncode=True,
                                               env=self.new_defaults(minimum))
                self.assertEqual(code, 0, output)
                self.assertIn(GIT + "reset --hard origin/master", output)

    def test_update_from_github_without_min_python(self):
        # a program_defaults.py without the MIN_PYTHON line: genmon 2.0's 3.9
        config = self.config_folder("etc genmon")
        code, output = self.run_script("genmonmaint.sh", "-u", "-n", "-c", config, returncode=True)
        self.assertEqual(code, 0, output)
        self.assertIn(GIT + "reset --hard origin/master", output)
        self.assertNotIn("config --global", output)  # root's git config is not changed


# -------------------------------------------------------------------------------
class PythonPathTests(unittest.TestCase):

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="genmon_paths_")
        self.addCleanup(shutil.rmtree, self.root)

    def make(self, folder, name):
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        with open(path, "w") as f:
            f.write("x\n")
        return path

    def test_sendlogfiles(self):
        # the files from the log and config folders (they were left out
        # without a trailing slash)
        import genmon

        log_file = self.make(os.path.join(self.root, "log"), "genmon.log")
        data_file = self.make(os.path.join(self.root, "conf"), "update.txt")
        # console logs (genloader.py) are sent when not empty
        console_file = self.make(os.path.join(self.root, "log"), "genserv_console.log")
        open(os.path.join(self.root, "log", "genslack_console.log"), "w").close()
        for slash in ["", "/"]:
            with self.subTest(slash=slash or "no slash"):
                monitor = types.SimpleNamespace(
                    LogLocation=os.path.join(self.root, "log") + slash,
                    ConfigFilePath=os.path.join(self.root, "conf") + slash,
                    LogErrorLine=mock.Mock())
                files = [os.path.normpath(f) for f in genmon.Monitor.GetLogFileNames(monitor)]
                self.assertEqual(files, [log_file, console_file, data_file])

    def test_one_time_maint(self):
        # old config files in the genmon folder are moved into the config
        # folder, with or without a trailing slash
        import genloader

        for slash in ["", "/"]:
            with self.subTest(slash=slash or "no slash"):
                genmon_dir = os.path.join(self.root, "genmon" + slash.replace("/", "s"))
                conf = os.path.join(self.root, "conf" + slash.replace("/", "s"))
                old = self.make(genmon_dir, "outage.txt")
                log = logging.getLogger("paths_test")
                log.handlers, log.propagate = [logging.NullHandler()], False
                real_isfile = os.path.isfile

                def isfile(path):
                    # this computer's /etc is left alone
                    return False if str(path).startswith("/etc/") else real_isfile(path)

                with mock.patch.object(genloader.os.path, "dirname", return_value=genmon_dir), \
                        mock.patch.object(genloader.os.path, "realpath", side_effect=lambda p: p), \
                        mock.patch.object(genloader.os.path, "isfile", side_effect=isfile):
                    genloader.Loader.OneTimeMaint(conf + slash, log)
                self.assertTrue(os.path.isfile(os.path.join(conf, "outage.txt")))
                self.assertFalse(os.path.exists(old))


# -------------------------------------------------------------------------------
class GenservScriptTests(unittest.TestCase):
    """genserv runs genmonmaint.sh / startgenmon.sh with the folders quoted
    (backup, restore and logs from the web page)."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from genserv_fixture import GenServFixture

        cls.fixture = GenServFixture("open").start()
        cls.genserv = cls.fixture.instance

    @classmethod
    def tearDownClass(cls):
        cls.fixture.stop()

    def last_command(self):
        return self.fixture.shell_calls()[-1]

    def test_folders_with_spaces(self):
        import shlex

        saved = (self.genserv.ConfigFilePath, self.genserv.loglocation)
        self.addCleanup(setattr, self.genserv, "ConfigFilePath", saved[0])
        self.addCleanup(setattr, self.genserv, "loglocation", saved[1])
        self.genserv.ConfigFilePath = "/home/pi/my gen/conf"
        self.genserv.loglocation = "/home/pi/my gen/logs/"
        script = "<RUN>/genmonmaint.sh"  # the fixture shows its folder as <RUN>

        self.genserv.Backup()
        self.assertEqual(shlex.split(self.last_command()[len("SHELL "):]),
                         ["/bin/bash", script, "-b", "-c", "/home/pi/my gen/conf"])
        self.genserv.RestoreBackup("/tmp/my backup.tar.gz")
        self.assertEqual(shlex.split(self.last_command()[len("SHELL "):]),
                         ["/bin/bash", script, "-t", "/tmp/my backup.tar.gz", "-c", "/home/pi/my gen/conf"])
        self.genserv.GetLogs()
        self.assertIn(["-l", "/home/pi/my gen/logs/"],
                      [shlex.split(c[len("SHELL "):])[2:4] for c in self.fixture.shell_calls()])


if __name__ == "__main__":
    unittest.main()

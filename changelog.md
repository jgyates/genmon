# Change Log
All notable changes to this project will be documented in this file.

## 2.0.8 - unreleased
- Web interface translation: the names, descriptions, settings and choices on the Add-Ons page are now translated, with Russian for all 28 add-ons. The saved values stay in English, and Search finds an add-on by its translated or its English name (PR #1650)
- Web interface translation: Russian for the Kohler RDC2 controller and its settings, and for the remaining texts of the other controllers. The Kohler RDC2 connection rows and the packet count on the Monitor page are now translated (PR #1651)
- Web interface translation: Spanish, French and German for the add-ons and the Kohler RDC2, and for the remaining texts of the other controllers
- Web interface translation: corrections to the French and German texts from a second review by a native speaker (thanks MichaelB2018)
- Alternate Date Format now also applies to the Controller Date of the Briggs & Stratton GC-1032, the Commission Date of the Basler DGC-2020HD, the service due dates and logs of the Power Zone 410 and Evolution Liquid Cooled, the Generator Date of the Evolution Liquid Cooled and the event log of the PowerZone Pro. If the setting is on, these dates also change to day first in MQTT and the JSON API. Nothing changes if it is off (the default). For controller files (data/controller) there is a new key, "month_first" (PR #1652)
- Fixed log entries from October missing from the run, alarm and service logs of the Evolution Liquid Cooled and Power Zone 410
- genexercise: fixed the add-on settings page showing Exercise Type as Quiet when genexercise.conf had "normal" in lower case, as the supplied file did. Saving the page then changed the exercise to Quiet. If you turned on Enhanced Exercise from the Add-Ons page, please check its Exercise Type
- genexercise: fixed no exercise starting again until the add-on was restarted, if the generator was not running after the warmup of a transfer exercise. Fixed a biweekly exercise running every three weeks when the generator's time is used (use_gen_time). Thanks to Harsh-741-hash (issue #1656)
- Evolution controllers: fixed the fuel consumption missing until genmon was restarted, if it was first calculated before the kW rating, fuel type or model had been read from the controller. This also logged a series of "Error in GetFuelParamsFromFile" messages
- MQTT, MQTT Input and Home Assistant add-ons (genmqtt, genmqttin, genhomeassistant): they no longer exit if the MQTT broker is not available when they start, and connect once it is. The first failed connection is logged, the next ones only with debug on. genmqtt and genhomeassistant now publish all current values after each reconnect; before, a value that changed while the broker was down was not sent until it changed again. Thanks to mefbgil (issue #1653)
- Kohler RDC2 (beta): the run hours on the Dashboard engine tile showed 0; they now show the engine runtime, the value the Kohler app shows. On the Maintenance page this value is now Total Run Hours (it was Run Hours Since Maintenance; the Kohler app shows no runtime since maintenance), and the Total Run Hours line that never showed a value is gone. In MQTT and Home Assistant, "Run Hours Since Maintenance" is now "Total Run Hours" (discussion #1161, thanks csandrews68 and jmlheureux)
- Kohler RDC2 (beta): Engine Temperature is no longer shown on the Status page (or in MQTT and Home Assistant). The value is not a temperature on air-cooled sets, which have no coolant sensor: it showed 365 F seconds after a start. Lube Oil Temperature, the real sensor, is still shown (discussion #1161, thanks csandrews68 and jmlheureux)
- Automated Feedback: a saved report of unknown values is no longer deleted without being sent if Automated Feedback is turned on before outbound email is set up. It is kept and sent at the first start with outbound email enabled
- Kohler RDC2 (beta) and custom controllers: the "Unknown Base State" log entry and feedback report now include the raw register values, so a state genmon does not know yet can be added from the log (discussion #1161, thanks csandrews68)
- Fixed the WiFi Signal tile missing from the Dashboard until genmon was restarted, if there was no WiFi signal when genmon started (e.g. WiFi was not connected yet). It is now added within about a minute of WiFi connecting (discussion #1657)
- Kohler RDC2 (beta): Submit Logs on the About page now also attaches the newest capture files, as one zip of up to 5 MB, when Record Kohler RDC Captures is on. The private data in the captures is already replaced. Older captures can still be emailed to generatormonitor.software@gmail.com
- Kohler RDC2 (beta): fixed an Unknown Base State report (and the Automated Feedback banner) when the controller starts a test from the Kohler app. The controller reports engine state 23 for about a second before cranking; it now shows as Starting (discussion #1161, thanks csandrews68)
- Kohler RDC2 (beta): commands from the Kohler app on controllers that use devices.rehlko.com (a test started from the app, for one) are now read as messages. Before, they were passed on to the controller but not seen. They are counted on the Monitor page (Cloud Commands, and Command Replies for the controller's answers), logged in kohler_rdc.log the first 20 times after each start, and recorded in the captures, with the private values replaced. Other data from the Kohler cloud that genmon does not read is counted (Cloud Bytes Skipped), noted once in kohler_rdc.log and recorded in the captures (discussion #1161, thanks csandrews68)
- Kohler RDC2 (beta): the Nominal RPM setting (Settings, General) now sets the RPM gauge and the Nominal RPM shown on the Maintenance page. It was fixed at 3600, so on 1800 RPM sets, such as the liquid-cooled 48RCLC, the gauge read far too low. Not set, it is still 3600 (discussion #1161, thanks Mehrdadg)
- Kohler RDC2 (beta): liquid-cooled sets (such as the 48RCLC) now show the Coolant Temperature and Oil Pressure while the engine runs, and the Engine Compartment Temperature, on the Status page (and in MQTT and Home Assistant), as the Kohler app does. Air-cooled sets do not send these values, and they are not shown there (discussion #1161, thanks Mehrdadg)
- Kohler RDC2 (beta): the Exercise Mode names now match the Kohler app: Unloaded Cycle (was "Unloaded") and Eco Exercise Cycle (was not shown), as well as Unloaded Full Speed and Loaded Full Speed, all confirmed by changing the mode in the Kohler app (discussion #1161, thanks csandrews68)
- Kohler RDC2 (beta): fixed an Unknown Base State report (and the Automated Feedback banner) during a Loaded Full Speed exercise started from the Kohler app. The controller reports engine state 11; it now shows as Exercising (Loaded Full Speed) (discussion #1161, thanks csandrews68)
- Kohler RDC2 (beta): the Status page (and MQTT and Home Assistant) now shows the Transfer Switch position, Utility or Generator, in the Line section. Generator Status shows "Full Speed" where it showed "Unloaded Full Speed": the controller also reports it while the generator still carries the load after utility returns. The Registers page now names the load and utility lost values (discussion #1161, thanks arw00d)
- Kohler RDC2 (beta): new Kohler Exercise Commands (Beta) setting (Settings, Advanced; off by default, for testers). With it on, the Maintenance page can start an exercise now (Unloaded Cycle, Unloaded Full Speed, Loaded Full Speed or Eco Exercise Cycle), set the exercise mode and set the date and time of the next exercise, as the Kohler app does. genmon sends them to the controller the way the Kohler cloud does, and the controller's answer is shown. genmon can't stop an exercise once started. The start buttons and the exercise mode are also in Home Assistant. An exercise started from the Kohler app is now named in kohler_rdc.log, and the Monitor page counts the commands genmon sent (Sent by genmon) (discussion #1161, thanks csandrews68)
- Kohler RDC2 (beta): with the Kohler Cloud Connection set to auto, the Kohler app showed no connection for about 5 minutes after genmon started (or restarted, after a settings change, for one): genmon stood in for the cloud until the internet had worked for 5 minutes. That wait is meant for after an outage; when the internet works at startup, genmon now passes the connection on to the cloud right away (discussion #1161, thanks arw00d)
- Home Assistant add-on (genhomeassistant): fixed the add-on stopping at startup with the Kohler RDC2, Kohler APM402, Cummins PCC1302 and Basler DGC-2020HD controllers ("Custom controller JSON file not found"). A controller without its own file in data/homeassistant now gets the common entities (discussion #1161, thanks csandrews68)
- Fixed the Additional Watchdog Timeout setting being ignored once it held a decimal value such as 0.0, as the Settings page saves it. genmon_console.log showed "invalid literal for int()" for watchdog_addition at each start
- Fixed "No section" errors in genserv.log when the web interface started before genmon was ready, with controllers that have no register tooltips in data/tooltips.txt, such as the Kohler RDC2
- Fixed the register labels missing from the Registers page of custom controllers (and the Kohler RDC2) until the web interface was restarted, if it started before genmon had read the registers. The web interface now asks genmon for them again, at most every 30 seconds, until it has them
- Fixed the text boxes of the Custom Commands on the Maintenance page being hard to read with the dark theme: they did not use the web interface's input style (discussion #1161, thanks Mehrdadg)
- Custom Commands on the Maintenance page: an input can now be a list of choices (a new "options" key in the command_sequence entry, each value with its name) or, with the type "datetime", a date and time picker. The Kohler RDC2 Set Exercise Mode now lists the modes by name, and Set Next Exercise has a date and time picker. The values sent are the same, so Home Assistant and setremote are not affected (discussion #1161, thanks Mehrdadg)
- Kohler RDC2 (beta): fixed the exercise commands showing "Command executed" when the controller had refused them. The controller answers a refused command too, and genmon did not read the result in the answer. Now an error is shown, for example for the Eco Exercise Cycle mode on a model that does not have it (48RCLC), or for an exercise started while the engine is still stopping from the last one (discussion #1161, thanks Mehrdadg)
- Kohler RDC2 (beta): new Set Exercise Duration command (10 to 30 minutes, the range the Kohler app offers) on the Maintenance page and in Home Assistant, with the Kohler Exercise Commands (Beta) setting on (discussion #1161, thanks Mehrdadg)
- Fixed the Exercise section missing from the Maintenance page of controllers without exercise schedule controls, such as the Kohler RDC2. The values (Exercise Mode, Frequency, Duration and Next Exercise) were only in MQTT, Home Assistant and the JSON API (discussion #1161, thanks k5map)
- Kohler RDC2 (beta): the Maintenance page (and MQTT and Home Assistant) now shows Engine Starts, the number of engine starts the controller has counted (discussion #1161, thanks Mehrdadg)
- Kohler RDC2 (beta): the capture files (Record Kohler RDC Captures) now also have the controller's serial number, MAC address and network addresses replaced with made up values. Serial numbers and IDs of exactly 4 or 8 characters are now replaced too. Files recorded before this update still have these values, so please don't post them
- Kohler RDC2 (beta): the Maintenance page (and MQTT and Home Assistant) now shows the Controller Serial Number, the Controller S/N on the controller's console. The Serial Number shown before is a different number (discussion #1161, thanks Mehrdadg)
- Kohler RDC2 (beta): the Maintenance page (and MQTT and Home Assistant) now shows the controller's Firmware Version, also on the About page. Generator Model is now Engine Model: the value is the engine's model (CH-1006 on a 26RCA). In Home Assistant this is a new sensor (discussion #1161, thanks csandrews68 and k5map)
- Kohler RDC2 (beta): fixed a Model Code of exactly 8 characters being shown backwards
- Fixed Fuel Type (Settings, General) showing Natural Gas when it was not set, and Natural Gas then not being saved, so the Maintenance page kept showing Unknown. It now shows Unknown until a fuel type is selected (discussion #1161, thanks csandrews68)
- The About page no longer shows empty Firmware and Hardware rows for controllers that do not report them
- Fixed the estimated fuel in the outage log often being too high: the fuel of earlier runs, such as an exercise in the days before the outage, could be included. Entries already in the log are not changed. Thanks to eeshsaxena (PR #1659)

## 2.0.7 -2026-12-26
- First step toward translating the web interface: added Language to Settings (language, default en). Each other choice is a translation file in static/lang (static/lang/<language>.json); Russian is included. In this first step the key/value rows and section headers of the Detailed Status, Maintenance, Outage, Logs, Monitor and About pages are translated. Everything else, and any text without a translation yet, is shown in English. Only what is shown on the page is translated: MQTT, Home Assistant, the logs and the data genmon sends stay in English. The page reloads after the setting is saved (PR #1614)
- Web interface translation: the Russian translation now covers the status, maintenance, outage, logs and monitor pages of every supported controller, including the Raspberry Pi and weather rows. Translations can now hold values and plural forms (the entry count on the Logs page). For translators: Genmon.i18n.debug(true) in the browser console records the text a page could not translate (Genmon.i18n.missing() and Genmon.i18n.dump() list it), and tests/check_lang.py checks a translation file and lists keys whose English text is no longer used (PR #1617)
- Service Journal: added a Print button, back from the 1.x web interface. It prints the entries shown (search and sort order applied) as a table with the date, type, engine hours and comment, headed by the site name and generator model (discussion #1619)
- Web interface translation: the labels and descriptions of the settings on the Settings page are now translated, and Search finds a setting by its translated or its English name. The category tabs, buttons and dialogs of the Settings page are still in English. Values a controller pads with spaces (the H-100 engine state) are now translated. The Russian translation was reviewed: terms now follow Generac's Russian manuals, and alarm texts end with the name the controller screen shows, e.g. (OVERCRANK) (PR #1620)
- genhalink: /api/info now says where genmon's web interface is: the User URL setting if set (WebURL), and HTTPS and the port genmon's web server uses (WebHTTPS, WebPort). The Home Assistant integration uses it for the device's Visit link and the link in update notices, which always pointed at port 8000 before
- Fixed the web interface not starting since 2.0.6 with a custom or Local CA HTTPS certificate on systems with Werkzeug older than 2.0, such as Raspberry Pi OS 11 (Bullseye) with its own python3-flask. genserv.log showed "Unable to create a self signed certificate, the web server can not start" (issue #1621)
- Fixed genserv and the add ons using full CPU and no longer getting answers from genmon when genmon closed the connection in the middle of an answer (e.g. when it was restarted). They now connect again and send the request again
- Fixed config files and tooltips with text outside ASCII (e.g. an em dash or Cyrillic) being read in the system's ANSI code page on Windows, so they showed as garbled text. Config files are now always read and written as UTF-8. Nothing changes on Linux (PR #1623)
- Web interface translation: shorter Russian alarm texts, so each fits in two lines on a phone. Search on the Settings page now also finds Enable Weather, Enable Outbound Email (SMTP) and Enable Inbound Email Commands (IMAP) by their English name (PR #1622)
- Web interface translation: the rest of the Settings page is now translated: the category tabs, the Security and Email sections, the HTTPS certificate choices, MFA setup, passkeys and backup codes, the Notifications, Advanced and System Actions panels, and the page's buttons and dialogs. The OK, Cancel and Confirm buttons and the restart dialog are translated on every page. The certificate import guide is still in English. The System Actions confirmation now names the button (e.g. Run "Reboot System"?) instead of the internal command, and the MFA notes now point to the Email tab instead of the Communication tab (PR #1624)
- Web interface translation: the certificate import guide (Settings, Security, Local CA mode) and the navigation menu are now translated. The guide's browser tabs now wrap on narrow screens, so the Android tab is no longer cut off on a phone (PR #1625)
- Web interface translation: the advisory messages under the Settings fields (e.g. "Must be between 1500 and 4000", "Invalid email address") are now translated. A language file can now translate a word differently as a status name and as a status value. Unused pieces of sentences removed from the Russian file (PR #1626)
- Web interface translation: the Dashboard (tile titles and labels, status values such as "Stopped in Alarm", the edit controls, the hidden tile drawer, the clock, weather and overview tiles and the outage texts), the welcome tour and the frame around every page (connection state, header indicators, status badge, the "Denied" and "Unsaved Changes" dialogs) are now translated. The tile edit controls now wrap inside a narrow tile instead of running past it, and the gauge style buttons now show "Round gauge", "Half-round gauge" and "Bar gauge" when pointed at instead of the internal names (PR #1627)
- Web interface translation: units of measure (V, kW, Hz...) on the Dashboard gauges and tiles and in Detailed Status, the chart time range buttons, the overview and WiFi tile edit controls, the Copy buttons and list choices in Settings, the system health alert, and test email, MFA and passkey messages from the server are now translated. Passkey errors now show in a dialog instead of a browser alert (PR #1628)
- Web interface translation: dates, times and numbers are now shown in the page language: the header time, the Dashboard clock (including AM/PM and its date line), the times in Detailed Status, the decimal separator in values with a unit (e.g. 13,00 V in Russian) and the month and weekday names of the Logs calendar. English is unchanged. gui_status_json now also returns the monitor and generator times as ISO 8601 local time (DateISO), so the page can show them without misreading month and day; status_json and the MQTT data are unchanged. Passkey registration errors now always show in a dialog (PR #1629)
- Web interface translation: the remaining Dashboard numbers are now shown in the page language: engine hours on the engine tile, the gauge scale numbers, the thermometer tiles (CPU temperature), the weather temperature in the header and the dates on the power and temperature chart axes and tooltips (e.g. 19.11 instead of 11/19 in Russian). English is unchanged (PR #1631)
- genhalink: fixed the CPU Temperature entity in Home Assistant sometimes showing the value in degrees C with a unit of degrees F (e.g. 28.4 °F) when Use Metric Units is off. The entity now always has the unit degrees C, and Home Assistant shows it in the unit the user chose. genhubitat also always reports the CPU temperature in degrees C now (genmon-ha issue #16)
- Fixed the CPU temperature thermometer on the Dashboard not showing (only its value) in older Safari versions, such as Safari on macOS 12 Monterey (issue #1632)
- genexercise: Monthly exercise can now run on the last chosen weekday of the month (e.g. the last Saturday): set Exercise Week of Month to -1. A month has four or five of each weekday, so 4 or 5 alone could not do this. Exercise Week of Month (exercise_nth_day_of_month: 1 - 5, -1 for the last, 0 for Exercise Day of Month) is now on the add-on settings page; it could only be set in genexercise.conf before. last_exercise in genexercise.conf is now saved for every frequency, not only Biweekly, so it no longer shows an old date with other frequencies. Thanks to hic281 (PR #1633)
- Settings: whole-number settings that can be negative now warn about a decimal value (e.g. 2.5) with "Must be a whole number"
- For developers: first step toward supporting controllers that do not use Modbus. A controller's protocol object is now self.Protocol (was self.ModBus) and derives from the new ProtocolBase (genmonlib/protocolbase.py), which holds what the code shared by all controllers uses. Controllers create it with GeneratorController.CreateProtocol(), and the communication watchdog in genmon.py now asks the protocol for its check interval (GetWatchdogPollTime) instead of reading Modbus settings. Nothing changes for current controllers
- Fixed Remember me not working with Sign in with Passkey: a passkey login always ended when the browser ended its session (closed, or stopped in the background on a phone), so it asked for a login again after a while, even with Remember Me (days) set. The Remember me box on the login page now also applies to a passkey login (thanks MichaelB2018)
- Web interface translation: the Maintenance page is now translated: card titles, buttons, hints, the confirmation and result dialogs, the exercise schedule (day and frequency lists and the current schedule) and the switch position. The service dates, the "hours or date" service due values, fuel use and engine hours are shown in the page language (e.g. 25.03.2021 and 0,17 h in Russian), reading dates in the order the Alternate Date Format setting gives. The Dashboard weather temperature and the CPU temperature in the header now also use the page's decimal separator. English is unchanged (PR #1634)
- Web interface translation: the Outage and Logs pages are now translated: page titles, empty states and the logs calendar legend, buttons and tooltips. Log lines on the Logs page, the Recent entries tile and Detailed Status show the date in the page language (e.g. 08.07.2020, 13:18:46), reading dates in the order the Alternate Date Format setting gives, and Evolution and Power Zone alarm lines show the translated alarm name and code. Outage log lines and the outage status line are also translated. In every language, the logs calendar no longer prints a partial first month's label over the next month's, and custom button dialogs no longer show "&" as "&amp;". English is otherwise unchanged (PR #1635)
- Web interface translation: the Monitor page is now translated: the page title, section titles, the run time ("Generator Monitor running for 2 days, 3:04:05."), the power log size, the Raspberry Pi throttling values and the Architecture, OS Release, Processor and WLAN ESSID rows. Decimal numbers on the page use the page language's decimal sign. Values the system reports (e.g. the processor name) stay as given. English is unchanged (PR #1636)
- Web interface translation: the Service Journal page is now translated: the page title, the New Entry form, search, sort and print, the edit and delete dialogs and the error messages. The entry types are shown in the page language, also for entries already in the log; the log still stores them in English. Entry dates and engine hours are shown in the page language (e.g. 21.12.2026, 14:07 and 123,4 h in Russian), and the printout has translated headings, entry count and print date. English is unchanged (PR #1637)
- Web interface translation: the Add-Ons page is now translated: the page title, the All / Installed / Available filters and sections, search, the empty and error messages, the Active and New badges, the Documentation links, the install dialog, the settings dialog and its buttons, and the restart message. The add-on names, descriptions and settings are still shown in English. In every language, an add-on name with "&" no longer shows as "&amp;" in the install and restart dialogs. English is otherwise unchanged (PR #1638)
- Web interface translation: the About page is now translated: the page title, the update banner, the credits, the Software, Generator, Request Help and Actions cards and their buttons, and the dialogs for submitting registers and logs, importing the configuration, updating, restarting and downloading. The answers genmon gives when registers or logs are submitted are shown in the page language. The changelog itself stays in English. English is unchanged (PR #1639)
- Web interface translation: the Modbus page is now translated (the register names and values stay in English), as are the alarm and run log lines of the H-100 and ComAp controllers, the weather on the Dashboard and Monitor pages (genmon, MQTT and Home Assistant still get the weather in English) and the remaining Dashboard tile names of other controllers. English is unchanged (PR #1640)
- Web interface translation: the login, multi-factor authentication and locked pages are now translated, as are the header buttons and the loading text of the main page. The web server reads the translation file for these pages, which are shown before the page script loads. The error messages of "Email me a code" and of passkey login are in the page language too. On the Modbus page "Total" is now "Change ratio", the ratio of changed to unchanged registers it always showed. English is otherwise unchanged (PR #1641)
- Web interface translation: the remaining texts are now translated: the Evolution alarm and log texts, the custom command buttons on the Maintenance page (the command sent to the controller is unchanged), values that join several states (e.g. "Running, Fuel Relay Open"), more units, and a few other labels and messages. The alarm tables of the other controllers are still in English. Fixed the Outage page of custom controllers showing "No Supported" instead of "Not Supported" (PR #1642)
- ComAp: Total kW Hours on the Maintenance page now shows its unit as kWh (it showed h)
- Web interface translation: decimals without a unit on the Maintenance page are shown with the decimal sign of the page language (version and firmware numbers are not changed), dates and numbers are formatted faster, and a damaged translation file no longer stops the login page from opening (it is shown in English). Removed the old Notifications page that no menu linked to; the Notifications panel in Settings is unchanged. For translators: tests/check_lang.py <language> --missing lists what a translation file does not have yet (PR #1643)
- Web interface translation: Russian now covers the alarm, input and output texts of all the other controllers: the Generac industrial controllers (H-100, G-Panel, Power Zone), ComAp and the controllers in data/controller (PR #1644)
- Fixed spelling in alarm texts: H-100 / G-Panel "Alarm Acknowledge", "Carbon Monoxide Alarm", "High Inlet Manifold Temp Warning" and "Low Gas Pressure Shutoff", and ComAp "AOUT 3 Level 2" (was "AOUT 3 AlarmLevel 2"). These texts are also sent over MQTT, so a rule that matched the old spelling needs the new one
- Pushover add-on: messages are sent in the language set in Settings (Language), using the translation files of the web interface. With English, the default, the messages are unchanged. The other notification add-ons and genmon's email messages are still sent in English (PR #1645)
- Notification add-ons: Slack, CallMeBot, SMS (Twilio), SMS (voip.ms), Email to SMS and Syslog also send their messages in the language set in Settings; with English, the default, they are unchanged. An SMS with non-Latin letters (e.g. Cyrillic) holds 70 characters instead of 160, so longer messages may take several. Syslog messages are written in that language too. The SMS (LTE modem) add-on and genmon's email messages stay in English. Pushover alarm messages now name the active alarms (up to five), e.g. "Generator Alarm: Low Battery" instead of "Generator Alarm". SMS (voip.ms) messages are cut to 160 characters, which voip.ms requires; a longer one was retried again and again (PR #1646)
- Network Interface Used (Monitor page) is now the interface of the default route, so a computer with a second network port (e.g. a USB Ethernet adapter, or ports joined in a bridge) shows the port it uses for its network connection, and the WiFi signal shows when WiFi is the connection. Before, it was the first port with a cable connected. Without a default route, or when the default route is a VPN tunnel, it is chosen as before. The Preferred Network Adapter setting (preferred_network_adapter) still takes precedence
- New controller (beta): Kohler (Rehlko) RDC2, used on Kohler residential standby generators. Set Controller Type to kohler_rdc. The RDC2 does not use Modbus: genmon reads the controller's connection to the Kohler cloud and passes it on, so the Kohler app keeps working, and can stand in for the cloud when the internet is down (Kohler Cloud Connection: auto, proxy or local). Shows the engine state, battery, temperatures, generator and utility voltage and frequency, exercise and maintenance information, and detects outages from the utility voltage. The values are also in Home Assistant (genhalink and the genmon Home Assistant integration). The controller does not send its kW rating or fuel type: set Maximum kW Output and Fuel Type on the Settings page. Alarms, the switch position, run hours and remote start and stop are not supported yet. The controller's connection is sent to genmon by a DNS entry, a port forward, or the new OtherApps/kohler_rdc_network.sh, which puts a Pi with two network ports in the controller's cable (bridge or routed mode). If the router answers all DNS queries itself (for example with ad blocking), so the Kohler cloud name points back at genmon, genmon looks the cloud up with DNS over HTTPS (Google or Cloudflare). Record Kohler RDC Captures saves anonymized captures to help add more values (a handshake that is not laid out as genmon knows it is left out, as its keys can not be found). See Appendix W in the wiki. Based on the protocol research by andrewroydshayes (discussion #1161)
- Custom controllers (Briggs & Stratton, Cummins, ComAp, DeepSea, Kohler APM, MEBAY, SmartGen, Basler, Power Zone 410): Nominal Frequency on the Maintenance page now has its unit (e.g. 60 Hz), so the Home Assistant entity has the unit Hz. The MQTT value changes from 60 to 60 Hz
- genhalink and genhubitat: the Phase entity is no longer a measurement, so Home Assistant shows 1 instead of 1.0. No Outage Log entity is made any more: it was only made before the first outage, as an empty value, and always showed unknown. An existing Outage Log entity stops updating and can be deleted in Home Assistant
- genmonmaint.sh -i: the connection type chosen during the install (onboard serial, serial over TCP/IP or USB serial) is now written to genmon.conf in the config folder given with -c. It always changed /etc/genmon/genmon.conf before
- genmon can now run as a user of its own instead of root (optional, systems with systemd): install genmon in /opt/genmon, then run sudo bash /opt/genmon/genmonmaint.sh -S user. This creates the user genmon (in the serial, GPIO, I2C, SPI, Bluetooth and video groups), gives it the genmon folder, the configuration folder and the log folder (logs in /var/log/ move to /var/log/genmon/), and starts genmon with a systemd service that runs it as that user and lets it use ports below 1024. A sudoers rule lets it restart or shut down the system and start or stop its own service, so the web interface buttons and updates keep working; nothing else runs as root. genmonmaint.sh -S on and -S off go back to running genmon as root. Running as root stays the default: nothing changes unless -S user is used. See Running genmon as its own user in the wiki (Software Overview)
- Web interface translation: added Spanish (Latin American), French and German (Settings, Monitor tab, Language). They cover the whole web interface, as Russian does. They are drafts that native speakers are reviewing: corrections are welcome in discussion #1531 or as a pull request against static/lang/<language>.json. The add-on descriptions and settings and genmon's email messages are still in English
- Maintenance page: the Reset Power Log & Fuel Estimate button now wraps onto a second line on a phone instead of running past the card when its text is long (e.g. in Spanish, French or German)
- Web interface translation: French and German reviewed and corrected by a native speaker (thanks MichaelB2018), including the proper German terms for under- and overvoltage alarms (Unterspannung, Überspannung) and the French abbreviation A2F for two-factor authentication
- Kohler RDC2 (beta): fixed Lube Oil Temperature showing about 7.7 billion °F when the oil is below 0 °C. Controller Temperature is now also read as a signed value (issue #1647, thanks jmlheureux)
- Kohler RDC2 (beta): Generator Status now shows "Unloaded Full Speed" during an unloaded full-speed exercise (it showed "Full Speed Diagnostics"). The MQTT value changes too (discussion #1161, thanks jmlheureux)
- Kohler RDC2 (beta): fixed the engine state showing as Unknown, and the generator not showing as exercising, during an unloaded full-speed exercise. Engine State now shows "Exercising (Unloaded Full Speed)" (thanks jmlheureux)
- Kohler RDC2 (beta): Exercise Frequency is now shown when the exercise is set to Monthly (every 28 days); it was left out of the Maintenance page (discussion #1161, thanks jmlheureux)
- Kohler RDC2 and custom controllers: with debug on, a value the controller does not send (such as Total Run Hours on some RDC2 firmware) and an unknown switch state are logged once, not every few seconds; the repeated lines made System Health report "Log file is reporting errors"
- Fixed gentankdiy not starting with gauge type 2 (magnetic angle sensor), a failed sensor read being sent as a half full tank, and one invalid line in the angle table stopping the add-on (PR #1649)
- Fixed DIY2TankSensorCalibrate.py (the calibration tool for gentankdiy gauge type 2): it crashed when recording a dial position or deleting an entry, did not accept a dial whose angle rises with the percentage, and used a failed sensor read as an angle of 0 degrees

## 2.0.6 -2026-12-13
- Fixed the power log totals (estimated fuel in the tank, monthly kW hours, fuel and run hours, outage fuel) counting only the newest 8000 entries (about 22 hours of running), so the estimated fuel in the tank stopped going down after that. Totals now use the whole log. "Maximum Entries in Power Log" (max_powerlog_entries) is now "Maximum Power Log Entries Shown": it only limits the entries shown in the power graph or returned by power_log_json, which are now spread over the time period instead of being the newest only
- Fixed the power log housekeeping reducing the log to its newest 8000 entries instead of removing entries older than three years. Once the log is 85% of its maximum size, entries older than three years are removed; if it is still 85% or more, the oldest entries are removed down to 70% of the maximum and a notice is sent. The log is no longer deleted when it reaches the maximum size, and housekeeping also runs while the generator is running
- The default maximum power log size (kwlogmax) is now 5 MB (about 640 hours of running) instead of 15 MB. Existing installs keep their setting
- The power log is read much faster at startup (about 30 times faster for a 15 MB log), and the estimated fuel in the tank no longer goes through the whole log each time it is shown
- Initial steps toward running genmon without root. Installs that start genmon with sudo (all current installs) work as before
- genmon, genloader and the add ons no longer require root on Linux. Without root they run when the user can write to the config folder, the log folder and the config files, and show a warning that the serial port, GPIO, I2C, Bluetooth and ports below 1024 need group membership or capabilities. Otherwise they stop and list what can not be written. The -h option now works without sudo
- genloader: stopping a module by name now only stops the copies run by the current user (root when started with sudo)
- New installs keep their log files in /var/log/genmon/ instead of directly in /var/log/ (loglocation in the genmon.conf installed). The folder is made on the first start. Existing installs are not changed: their genmon.conf keeps loglocation = /var/log/
- genloader: the log made at startup, before genloader's settings are read, now goes to the log folder set in genmon.conf (loglocation) instead of always /var/log/
- genloader: messages at startup (permission problems, "genloader already running") are now written to genloader.log as well as the console, since nothing reads the console when genmon is started from crontab. Starting and stopping each module is now recorded in genloader.log
- genloader: the console output of each program it starts (e.g. an error before the program's own log is set up) is now saved in <program>_console.log in the log folder, with the previous run's output in <program>_console.log.1. It was thrown away before. genmon keeps these files under 256 KB, and they are included when log files are sent or archived (genmonmaint.sh -l) if not empty
- genserv no longer writes a line for every web request to its console output
- Added an optional systemd service to start genmon at boot instead of crontab: genmonmaint.sh -S on -c <config folder> (and -S off to go back to crontab). Each copy of genmon has its own service, named after its config folder (genmon@etc-genmon for /etc/genmon), so stopping one never stops another. With the service, startgenmon.sh and restart / update from the web page go through systemd, genloader's messages are in the journal (journalctl -u genmon@etc-genmon), and genmon starts once the network is up instead of after a fixed 30 seconds. Crontab stays the default; nothing changes unless -S on is used
- Fixed genmonmaint.sh -i, with more than one copy of genmon on a system, replacing another copy's crontab entry instead of adding its own. Only the entry for the config folder being installed (-c) is added or corrected now, and a second entry for the same copy is removed
- The web interface now runs in the cheroot web server, made for production use, instead of Flask's built-in development server (installed by genloader like the other libraries; if it can not be used, genserv falls back to the Flask server and logs why). Clients that connect and then stall, sending nothing or stopping in the middle of the HTTPS handshake, no longer hold up anyone else: they wait without using one of the server's 20 worker threads, and are dropped after 10 seconds idle or 30 seconds in the handshake. Plain HTTP sent to the HTTPS port gets a message saying to use https. genserv.log shows which web server is running at each start, for example "Web server: cheroot 11.1.2, 20 threads, timeout 10 seconds, port 8443 (HTTPS)" or "Web server: Flask (Werkzeug 3.1.9), port 8000 (HTTP)"
- New genmon.conf settings for the web server, not shown in the web interface: web_threads (requests handled at the same time, default 20), web_timeout (seconds to wait on a client that stops sending, default 10) and web_use_flask (True runs the web interface in Flask's built-in server instead of cheroot, default False). An invalid value is logged and the default used
- Added Behind a Reverse Proxy to Advanced settings (web_behind_proxy, default off): turn it on when the web interface is reached through a reverse proxy such as Caddy or nginx. genserv then uses the X-Forwarded-For, X-Forwarded-Proto and X-Forwarded-Host headers from the proxy, so passkeys work with the name the browser uses. See the wiki, Appendix V
- Added HTTPS Handshake Timeout to Advanced settings (web_handshake_timeout): seconds a new HTTPS connection gets to finish its handshake, default 30
- A custom HTTPS certificate that can not be loaded (e.g. a key that does not match the certificate) now falls back to a self-signed certificate, as a missing certificate file already did. genserv exited before, leaving no web interface
- Requests larger than 11 MB are refused before they are read. The configuration upload (10 MB at most) read the whole file into memory before checking its size
- Fixed updating genmon (from the web page or genmonmaint.sh -u) when genmon is started by the systemd service: git refused to update the folder ("$HOME not set", "detected dubious ownership"), so nothing was updated. genmonmaint.sh no longer adds safe.directory '*' to root's git config on every update; it is given to each git command instead
- Fixed logging in with an authenticator app code when MFA was set up with an older version of genmon and pyotp 2.12.0 to 2.12.2 is installed: those versions refuse the 80 bit secrets older genmon versions made, so every code was rejected. Such a secret still works, and genserv.log suggests turning MFA off and on again for a stronger one. A short secret that is not in use (MFA not set up) is replaced at startup, which also stops the "Error setting up 2FA: Secrets must be at least 112 bits" message
- genmonmaint.sh now stops with an error on a word it does not know, such as restart. It ignored it before and did nothing, so genmonmaint.sh restart looked like it worked (startgenmon.sh starts, stops and restarts genmon)
- genloader: a library in the dependency list can now name the OS packages it needs (Apt), which are installed with apt-get when the library is installed. The build tools (cmake) are now checked with dpkg
- genloader without root: OS packages are installed with passwordless sudo when available (it never waits for a password), and libraries with pip when the user owns genmon's Python environment. What can not be installed is logged with the command to run, and a single command that installs all of them: genmonmaint.sh -d
- Added genmonmaint.sh -d and genloader.py -d: install the libraries and OS packages the enabled add ons need, without starting or stopping genmon
- genmonmaint.sh -i and -r now give genmon's Python environment (genenv) to the owner of the genmon folder, as an update (-u) already did, and genloader keeps the libraries it installs as root owned by that user, so genmon can install libraries without root later
- Home Assistant: fixed Evolution / Nexus creating a second Utility Voltage Maximum and Utility Voltage Minimum entity from the Outage page. The existing Utility Voltage Max / Min entities are renamed Utility Voltage Maximum / Minimum (the entity IDs do not change). The extra entities stop updating and can be deleted in Home Assistant (#1612, thanks @el0552t)
- Home Assistant: fixed Install on the genmon update entity running the update twice. The command reached the add on once for each of two overlapping MQTT subscriptions, and the two restarts stopped each other, so the new version was installed but genmon did not restart and the update stayed in progress. A second Install while an update is running is now ignored (#1615, thanks @rtvanhook)
- Fixed updating genmon from Home Assistant, or from the web page, for a copy of genmon whose config folder is not /etc/genmon: the update and the restart now use that copy's config folder. Home Assistant restarted the copy using /etc/genmon instead, and both wrote the update history (update.txt) to /etc/genmon
- Web interface: opening a page from the sidebar no longer loads its data twice and redraws it a second time a moment later (#1616, thanks @klinquist)
- Windows: the install list (OtherApps/win/requirements_win.txt) now matches the Linux one: pyasn1 0.6.5 (security fixes), cheroot and flask-compress added, paho-mqtt 1.6.1 and webauthn 2.7.0 pinned

## 2.0.5 -2026-12-01
- Evolution: Load Imbalance is now part of the standard status data (Status > Engine), so MQTT and Home Assistant get it again after it was removed from Experimental Sensors in 2.0.3 (#1600, thanks @inventor7777)
- Evolution: the Load Imbalance gauge is now always shown for air cooled units and external CTs. Unbalanced Load Capacity now only sets the warning threshold (zero still means no warnings) and the gauge warning zone (30% if zero)
- Web UI: the dashboard now rebuilds its gauges when the gauge list changes (after an update or settings change restarts genmon, or an add on starts sending data), so a browser refresh is no longer needed
- Fixed the Evolution three phase Current L3 value showing V instead of A
- Cummins PCC1302: phase and average currents are now read in whole amps (they were shown 10 times too low), which also corrects the calculated power (thanks @millerchada)
- Cummins PCC1302: power (kW) is now available over SNMP
- Security: a web UI command with a parameter can no longer run a second command added to the parameter. A request to genmon now runs one command (an email subject can still hold several)
- Fixed a maintenance journal note that contained a command name (e.g. clear_maint_log) running that command
- Security: wrong MFA codes now count toward the login lockout even when the password is entered again before each code
- Security: an empty user name and password no longer log in to the web UI when an account is not set up (for example the read only account, or the admin account when only LDAP login is used) (#1608, thanks Peter Wilfahrt @p-w)
- Fixed LDAP login failing for every user when only one of ldap_admingroup and ldap_readonlygroup is set
- Security: restoring a backup now refuses an archive with links or files outside genmon_backup/, or larger than 256 MB unpacked. genmonmaint.sh -t now returns an error when the restore fails
- Fixed custom controller buttons: when several buttons are sent in one command, all of them now run (only the first ran). They are all checked before any runs, and a failed button stops the ones after it
- Added model ID for Power Zone 200 18kw
- H-100: on single phase units the generator voltages and the HTS/MTS/STS switch utility voltages are now named L1-N, L2-N and L1-L2 (they were named A-B, B-C and C-A, but the controller reports line to neutral and line to line on single phase). MQTT topics and Home Assistant entities for these values change name on single phase units; the SNMP OIDs are unchanged (SNMP MIB entries can now list "alt_keywords")
- H-100: the controller's total kW hours are now shown in Maintenance > Service, when the controller provides them
- Home Assistant: Output Frequency is now published for H-100, Power Zone, Basler and ComAp, not only Evolution/Nexus (#1605, thanks @WestCoast2021)
- Added "Use 24 Hour Time" (use24hourtime) to show 24 hour time in the web UI clocks, the exercise time and service journal time inputs, and email time stamps. The web UI clocks no longer follow "Use Metric Units" (#1605, thanks @WestCoast2021)
- Custom controllers: the "Unknown Base State" report is no longer sent when the registers for the engine, generator and switch states have not been read (for example when communication with the controller is failing)
- Briggs & Stratton GC-1030 series: Generator Status now shows "Generating" during an outage on controllers that report Auto mode while running on load (it was blank)
- Briggs & Stratton GC-1030 series: Load Total Percent was shown 10 times too low
- Briggs & Stratton GC-1030 series: a controller firmware version with a two digit minor number was shown with an extra zero (3.18 was shown as 3.018)
- Briggs & Stratton GC-1030 series, three phase: the L3 Frequency gauge showed the L2 frequency, and the L3-L1 voltages were named L3-L2 (gauge) and Utility L2-L3 (Status > Line). MQTT topics and Home Assistant entities for these two voltages change name on three phase units

## 2.0.4 -2026-11-19
- Added initial support for Kohler APM402
- Web UI security updates (thanks @MichaelB2018 and @skipfire)
- Security: when the web UI uses HTTPS, genmon now accepts socket connections (port 9082) only from the same system, unless "Allow LAN access to genmon" (allow_local_access) is enabled. Add ons on the same system should leave monitor_address empty; an add on that uses the system's LAN address or hostname, or runs on another computer, needs allow_local_access enabled (#1602)
- Added Ambient Temp gauge for Evo 2.0
- Maintenance updates for some older addon program to convert to a class architecture
- Maintenance updates for genserv.py to convert to a class architecture
- Maintenande updates for genloader.py, bug fixes
- added conf file for genlog.py add on as an option instead of command line only
- fixed bug related to running multiple instances of genmon on one system
- added CI scripts to repo
- added test scripts for add on programs
- Added support for TLS 1.3 in upcoming python 3.14 for MQTT based addon programs
- security update: updated pyasn1 to 0.6.5
- MQTT based add ons now default to TLS version Auto (TLS 1.2 or newer). Existing settings are kept, note many brokers no longer accept TLS 1.0
- Low fuel messages now use the Fuel notification category and software update messages use the Updates category
- Fixed processing more than one email command at a time
- Fixed duplicate notifications when only some recipients failed (Pushover, Twilio SMS, VoIP SMS)
- Fixed gencallmebot site name, timeout and startup issues
- Added timeouts to web requests in add ons
- Fixed gentankutil sending tank 1 values as tank 2 when tank 2 could not be read
- Fixed gentankdiy reporting an empty tank on a read error
- Fixed genmopeka reporting 0% before the first sensor reading
- Fixed genexercise biweekly exercise running weekly
- Fixed custom controller list values with no separator
- Fixed genmqtt and genmqttin cert_reqs Optional and invalid TLS settings
- Fixed genmqtt numeric JSON objects in lists
- Fixed genmqttin fuel range check, CT power total and voltage legs
- Fixed genhomeassistant biweekly / monthly exercise and republishing after a Home Assistant restart
- genhomeassistant buttons now follow controller capabilities (start, transfer, set time)
- genhubitat updated with genhalink fixes (waits for genmon to start, set time button)
- genhalink and genhubitat now read monitor_address and use data/homeassistant/userdefined.json
- Fixed gensnmp walk order, high CPU when genmon data is not available, and the Evo Liquid Cooled nominal frequency OID
- Fixed genalexa delay after network errors, now uses start instead of start / transfer if there is no transfer switch
- Fixed gengpioin when the conf file is missing
- Corrected gengpioledblink pin description (header pin number, not GPIO number)
- gentemp sensors are now ordered by device ID, sensor names may need to be reordered
- gencustomgpio now writes userdefined.json atomically
- Removed deprecated pyOpenSSL calls for self signed certificates
- Fixed custom controller gauges: one gauge with an error no longer hides the gauges after it
- Fixed custom controller IEEE 754 half and double values, float config values and list entries with exec
- Custom controllers now default to 100 kW if rated kW is not set, and 480V if a float rated voltage reads 0
- Fixed custom controller simulation files with coil or input registers
- Fixed weather wind direction and speed
- Fixed WiFi signal strength showing a positive dBm value when iw is not available
- Pressure gauge color zones now scale with the nominal value and stay within the gauge
- Gauge labels now go up to the gauge maximum
- genmqtt now only subscribes to the command topic (all topics if debug is True)
- Fixed line voltage gauges with no nominal value and gauges with text values
- Fixed copying over a longer file leaving old data at the end of the file
- Fixed getdebug command error when a thread has stopped
- macOS is no longer detected as Windows (in testing modes)
- Added tests for custom controllers and shared library modules
- Fixed Power Zone Pro Oil Filter Life, Air Filter Life and Target RPM (Low Speed) on the maintenance page
- Fixed Power Zone Pro input "Transfer Generator Power / Bias Share Active" label
- Fixed add ons and the web interface checking for genmon in a tight loop while genmon starts
- genmonmaint.sh stops an update, backup or restore if it cannot change to the genmon folder
- Added lint checks (pyflakes, shellcheck) to CI and removed unused code
- Added anonymized register captures so CI tests the Generac and custom controllers with the generator simulator
- genmonmaint.sh now handles folder names with spaces, and fixed the restore and update history with such names
- Added tests for the Evolution, Nexus, H-100 and Power Zone controllers (commands, states, alarms, outages)
- Power Zone remote commands cleartalarm and silencetalarm renamed clearalarm and silencealarm, with matching replies
- Fixed Power Zone engine state spelling "Engine Running Utility Loss"
- Evolution engine state 9 is now always "Stopped", and removed the unused "Off via Remote Command" switch state
- Evolution setquiet now only accepts on or off (values like "none" turned quiet mode on)
- Config (-c) and log (-l) folders now work with or without a trailing slash (backup, restore, log archive, sending log files)
- Folder names with spaces now work for startgenmon.sh and for backup, restore and log archive from the web interface
- Added tests/run_pi_tests.sh to test genmon on a Raspberry Pi (unit tests, simulator, and live tests with every capture)
- Simulator tests now run on a system where genmon is installed and running
- genloader and genmonmaint.sh remove the "tests" package the bleson library installs by mistake
- Tests can be run by name (python -m unittest tests.<name>) when another "tests" package is installed
- Fixed writing more than one coil at a time (Modbus function 0x0F): only the first coil of each byte was set
- Fixed custom controller buttons in simulation mode, and IEEE 754 half / double values in the base controller
- Added tests for the shared controller code (buttons, maintenance log, add-on data, power log) and the Modbus protocol
- Maintenance log entries with an invalid date, type or comment are now rejected (they were saved)
- Fixed spelling in messages, tooltips, alarm descriptions, comments and docs; added a spell check (codespell) to the lint checks
- Fixed SNMP tank 2-4 fuel level OIDs being empty and tank 1 showing the last tank's level (regression in 2.0.3)
- Fixed Evolution 2.0 model ID 11 (20 kW 50 Hz 3 phase) detected as single phase (regression in 2.0.3)
- Email now checks the mail server's certificate when SSL or TLS is used (added in 2.0.3); added a Verify Server Certificate setting for mail servers with a self signed certificate
- Fixed dialogs not getting focus for screen readers (regression in 2.0.2); Escape closes dialogs and Tab stays in the open dialog
- Simulator test waits again for genmon to finish reading the logs before reporting a snapshot difference (occasional CI failure on slow runners)
- Software update notice links to the change log page on GitHub; web addresses in HTML email are now links
- Submit Registers / Submit Logs on the About page now show an error when outbound email is not set up
- The code hash (git commit) is now part of genmon's start info, so it is included in Submit Registers / Submit Logs and feedback emails; the web interface no longer runs a script to get it on each page load
- Faster startup with large sensor logs (a slow Pi could take minutes); sensor log files are now kept within Maximum Entries in Sensor Log, and trimmed instead of deleted at the size limit
- Clear Sensor Log now also clears the sensor charts (they showed the old data until genmon restarted)
- genmonmaint.sh install (-i) and update (-u) stop with a clear message when Python is older than 3.9, instead of failing part way or leaving a genmon that will not start; removed the Python 2 option (-p); startgenmon.sh still accepts -p from older crontab entries
- Since 2.0.3, web commands that change something (e.g. /cmd/setremote?setremote=start) need a POST with the X-CSRFToken header, so a plain URL answers an error. A URL works again with the token added (&csrf_token=<token>, the token is at /cmd/csrf_token). See the Web API section of Appendix C in the wiki
- Data files are now standard CSV files with a header row: fuel tables moved to data/fuel/*.csv, liquid cooled model tables to data/param/*.csv, and data/ALARMS.txt is now data/ALARMS.csv (alarm code and name only). Each data folder has a README.md describing the columns
- Fixed Nexus Liquid Cooled fuel type lookup error when the fuel type is not set in the controller
- Corrected Nexus Liquid Cooled model data: 100 kW 277/480 voltage and frequency, phase of 45 kW and 48 kW 5.4 L 3 phase models, removed a duplicate entry
- The alarm file is now read once instead of for every alarm lookup
- Added tests that check the data files
- Settings > Security certificate options (Quick, Trusted Local CA, Your Own Certificate) can now be selected with the keyboard (Tab and arrow keys) and are read by screen readers as a group of choices (#1588)
- More keyboard access in the web interface: add-on tiles (open settings or install with Enter or Space), dashboard Customize "add tile" buttons, Registers page cells (Enter shows the history chart) and the header system health icon can now be reached with Tab and used from the keyboard; on/off switches now show a focus outline when selected with the keyboard
- genmonmaint.sh update (-u, also used by Update Software in the web interface) now checks the Python version the new version of genmon needs before changing any files, and stops if this system's Python is too old. The minimum Python is now set in one place (MIN_PYTHON in genmonlib/program_defaults.py)
- Update Software in the web interface now shows why an update was not installed (i.e. the new version needs a newer Python) instead of reporting success and restarting
- genhomeassistant Active Alarms sensor now clears when the alarm goes away (it kept showing the last alarm), and is always created even if there is no alarm when genmon starts (#1591, thanks @jterrace)
- genmqtt and genhomeassistant now ignore and clear a retained command message on the broker; the broker sent it again on every reconnect, repeating the command (e.g. a remote start or software update) each time genmon restarted
- Fixed genmon failing to start when serial_parity is set to 1 or 2 in genmon.conf (#1593). serial_parity now accepts None/Odd/Even or 0/1/2
- Fixed serial_baud_rate being ignored for custom controllers. serial_rate is used if set, otherwise serial_baud_rate
- Fixed values with no unit (e.g. RPM, Power Factor, Total Run Hours) having a trailing space ("1801 " is now "1801") in the web interface, JSON, MQTT and Home Assistant. Automations that compare these values as exact text may need updating (#1595, thanks @nicktdot)
- Added support for the Cummins PowerCommand PCC1302 (PowerCommand 1.x) controller as a custom controller (Cummins_PCC1302.json), with an SNMP map. Monitoring only, no remote start / stop (#1594, thanks @millerchada)
- Custom controllers that read their rated values (voltage, frequency, phase, etc.) from registers are now detected even if those registers can not be read; the genmon settings are used until the registers are read (genmon stayed on "Waiting for comms")
- Home Assistant (native integration, genhalink) and Hubitat: BiWeekly / Monthly exercise and Exercise Day of Month are now only offered on controllers that support them (Enhanced Exercise Mode). Enhanced Exercise Mode was always reported as not supported; it is now read from genmon's exercise information
- Home Assistant (native integration and MQTT) and Hubitat: the Quiet Mode switch now shows the generator's quiet mode setting (it was always unknown)
- Home Assistant (native integration and MQTT) and Hubitat: the Power Zone 200 and Power Zone controllers are now recognized (they were treated as custom controllers). The Power Zone 200 now has the exercise controls and Set Generator Time, and only its own Start Exercise Cycle button (the duplicate Start Exercise button was removed); the Power Zone now has Set Generator Time
- Tests: added Evolution 2.0 and Power Zone 200 register captures for the simulator tests; tests/sim/anonymize_capture.py now also replaces the serial number in captures that store the registers as "Holding"
- Fixed the Service Journal new entry time defaulting to UTC instead of the browser's local time (#1596, thanks @djmike3404)
- Added a JSON Keys setting to genmqttin (MQTT Sensor Input) so values can be imported from topics that publish a JSON object, such as Shelly, Tasmota or Zigbee2MQTT devices. One topic can feed several sensors (#1597, thanks @dennis48755)
- genmopeka: a warning is now logged (and sent as a notice when notices are enabled) when a Mopeka sensor sends no new reading for 15 minutes or three poll cycles, whichever is longer. Before, the last tank level was sent with no warning when the Bluetooth adapter stopped receiving (#1610)
- genmopeka: when the Bluetooth adapter does not respond, the log now says so once, with how to restart it, instead of "[Errno 110] Connection timed out" every scan (#1610)
- genloader: "Removed bleson ... (installed by a library by mistake)" is no longer logged on every start, only when the files are removed



## 2.0.3 -2026-10-07
- Added support for an auxiliary alam log (see Advanced Settings to enable) and the Known Issues wiki for more info
- Added 'Note' category to the service journal
- Updated service journal to preserve line breaks (thanks MichaelB2018)
- remove pytz from requirements as it is no longer needed
- Performance improvements to genhubitat. thanks @bdwilson
- added remote alarm reset for Power Zone 200. thanks @karl-pizzolatto for the data and testing
- Added alarm log for PZ200. Only 10 log events are stored in the controller.
- Add the ability to extend the outage log past the default of 100 entries
- Added remote exercise button for supported controllers (Evo/Nexus)
- Fixed issue with Evo Liquid Cooled controllers with older firmware that cause a timeout when reading three specific registers 
- Corrected one issue with genhomeassistant.py (thanks @ahrens26)
- Improvement to web connectivity (thanks @skipfire)
- Update to improve loading on systems with long delays before the serial port is ready
- Updated alarm E-Codes for Power Zone 200
- Improved alarm handling for Evo 2.0 and Evo LC 4.5L
- Fixed bug with Modbus TCP support
- Fixed bug with custom controller handling some types of ieee754 values
- misc security improvements
- Added code hash value to About page
- Local LAN socket access to genmon is now disabled by default if authentication is enabled in the web interface. If you want enable this then look at the advanced setting named "Allow LAN access to genmon" 
- remove numerous python 2.x references in the code that are no longer used
- Update to make config and JSON file writes atomic to reduce file corruption if power is lost
- made iteration object in custom_controller be an int or an object

## 2.0.2 -2026-08-04
- New add on for Hubitat Elevation hub, Thanks @bdwilson
- Support for PowerZone 200. Note: a special cable is required. (Thanks @LSGONE, @BillyEll, @skipfire and @gm58)
- Support for Basler DGC-2020HD Controller
- Added start / transfer command for PowerZone 200 (Thanks @LSGONE and @BillyEll)
- Updates to correct web UI cache issue (thanks MichaelB2018)
- Updates to improve compatibility with screen readers (thanks @skipfire)
- Corrected serial number look up (thanks MichaelB2018)
- Update to add new gauge type for Wifi and adjusted the signal strength dBm to percent conversion (thanks MichaelB2018)
- Added Nee-vo tank monitor add on (thanks @@momoz)
- Update for better alarm handing on Power Zone 200
- Minor update to feedback email so they are always sent as plain text
- Updated gensnmp to support pysnmp version 7.1.21 (the last version to support python 3.9)
- Updated alarm codes for EvoLC 4.5L
- Added the ability to unhide the password when logging in (thanks @MichaleB2018)
- Fixed imported buttons (import_buttons) not appearing on the Maintenance page for controllers without built-in buttons (thanks @mattgraham)
- Allow script-type imported command buttons to execute without a register value
- Added example generator start / stop / transfer imported command buttons
- Fixed service due dates showing one day late outside US time zones (Evolution, Nexus, Power Zone 410, Evolution Liquid Cooled custom controller)


## 2.0.1 -2026-05-18
- Various bug fixes and typo corrections
- Added per module dependency checking that should help with quicker updates when new modules are added. Thanks @klinquist
- Bug fixes to genhalink add on. Thanks @MichaelB2018 and @jmActifio
- Added temperature graphs to Dashboard. Thanks @zachliu
- Minor bug fix for temperature graphs
- Added option to not divided utility volts for 3 phase Evoltuion Air Cooled units.
- Added TCP keep alive option
- Added setting in Web UI to adjust light / dark theme based on browser settings Thanks @soumya92
- Performance improvement for temperature graphs, Thanks @MichaelB2018
- New add on for Otodata Bluetooth propane tank sensor, Thanks @bdwilson
- Update to change the web app cache priority that may fix some networks with slow loading web pages

## 2.0.0 -2026-04-05
- Major update to UI Thanks @MichaelB2018
- Dark / Light Mode
- New ability to resize and select gauge types
- Movement to gauge position and size is remembered
- Updates to HTTPs and many security improvements
- New HA addon (genhalink) @MichaelB2018
- New HA custom component @MichaelB2018
- Restore previous backup from Web Interface
- Updates for Briggs and Stratton to support more info and three phase
- Added "ignore_alarms" config parameter for custom controllers
- Update for pyowm to support API version 3.5 or 2.10 for weather

## V1.20.00 -2026-03-10
- Added HA addon JSON files for all current custom controller variants
- Fixed bug in custom controller fuel sensor gauge
- Fix minor bug in Kholer support
- Fix minor issue with Briggs & Stratton gauge 
- Updates to prepare for genmon 2.0 update
- Minor update to json definitions for HA add on

## V1.19.08 -2026-01-29
- Added "Generator State" value for Evolution 2.0 and power pact models on the Status page
- Added a new add on for Home Assistant auto discovery. Thanks @jtubb
- Fix for Chrome for Windows status bar issue in web UI. Thanks @MichaelB2018
- Update to correct negative temp values for Briggs and Stratton
- Updates to better support genmon running under Windows
- Added remote commands for Mebay controller
- Minor updates to genmqtt reconnect intervals

## V1.19.07 -2025-10-01
- Added SNMP JSON support for Briggs and Stratton (thanks @zinglo)
- minor update to correct validation issue with imported buttons in web UI
- minor update to install script to reduce install time on some platforms (thanks @nkm8)
- minor updates to engine status codes for Evo 2.0
- Updated install to use rpi-lgpio instead of RPi.GPIO
- Updates for Raspberry Pi OS trixie
- Added new gauge to display load imbalance between leg 1 and 2 for Evo controllers with readable CTs
- Changed the values displayed in Unsupported Sensors to be more of a catch all for additional data
- Renamed Unsupported Sensors to Experimental Data
- update for JSON export in web UI (thanks @raptor-b)
- removed version requirement for pyopenssl, latest version is now used since this appeared to break the 32 bit trixie install
- Corrected typo on Settings page
- Corrected issue with IP address being printed twice in alarm emails on some controllers
- Updated DeepSee config to allow changing the generator parameters from the web interface
- On Maint page, Renamed "Hours of Protection" to "Time Since Activation" for Evoltuion 
- Added advanced settings option to display Hours of Protection as years, days, hours
- Corrected SNMP issue on some Evo items on the maint page

## V1.19.06 -2025-05-21
- Minor update to allow the wifi gauge to work on some USB wifi drivers
- Minor update to change the display of gauges for Evo2 three phase models
- Added Maintenance data to email notification text
- Added Advanced Settings option to show the wifi gauge as a percent instead of signal strength to better support some USB wifi adapters
- New Add On program for CentriConnect.com My Propane tank monitor
- Update to change the default state of the option to ignore unknown values from Evo2 (now defaults to on)
- Minor mod to help filter invalid data from Evo2 tied to known issue in wiki
- Minor update to Briggs and Stratton to support negative temp values for Ambient Temp sensor

## V1.19.05 -2024-12-27
- Added new log and alarm info for Evolution 4.5L
- Added support for MEBAY DC4x, DC5x, DC6x, DC7x, DC8x and DC9x controllers
- Added display of battery charger current for Evo
- Added system IP address to most outbound notification emails
- Corrected problem with custom controllers using even parity
- Updated bleson python package to work around error when using genmopeka sensor add on 
- Added option to disable utility info in Briggs and Stratton support for off grid mode
- Added and additional check for adding external gauges
- Corrected conflict with RPM sensor an Raw RPM sensor that would cause incorrect data in some add ons if "Display Unknown Sensors" was active with SNMP or MQTT add ons.
- Selected optimizations for the power log for increased accuracy and performance
- Updates for SmartGen HGM40x0 controller
- Added the ability to add a button to the maintenance page that calls a script
- Update to allow single holding register and single coil modbus reads (modbus function 0x05 and 0x06) for JSON custom controller definitions

## V1.19.04 -2024-08-21
- Corrected issue with saving service journal with HTTPS enabled
- Added new alarm code for Nexus
- Change to pysnmp library v6.x changed so locking to version 5.1.0
- Updated method to reduce the power log
- Minor update to force legacy writes for exercise cycles with older firmware on Evolution 1.0
- Added option to genmqtt add on to optionally retain data at the broker
- Updated Briggs support to include text output for better MQTT support
- Corrected on bug in fuel calculation for 32kW Evolution based Propane Liquid Cooled units
- Corrected bug in Briggs and Stratton controller definition. Changed name of some gauges to better describe the value.
- Added new alarm code for Nexus Evolution
- Minor mod to maintenance page update to allow for faster loading
- Corrected one issue with power log error check
- added check for python being installed in the install script
- Corrected one error in definition of modbus exception code
- Updated install to use version of pyopenssl from earlier in 2024 to avoid and error introduced with the new version
- Minor update to correct formatting issue with bus voltage on PowerZone Sync
- Added new alarm ID for internal controller fault for Evolution / Nexus
- Updated External Temp Sensor add on to support non zero minimum values
- More updates to allow for correct display on PowerZone Sync

## V1.19.03 -2024-04-19
- New add on program genmqttin.py. See wiki and add on page for details
- Update to serialconfig.py to support file location changes with config.txt and cmdline.txt in latest Raspberry Pi firmware versions
- Minor update to genmonmaint.sh to use Ubuntu serial device names if Non Raspberry pi OS detected 
- Minor update for better error handling when getting CPU temp
- Minor update for better error reporting with email failures
- Corrected issue with login page errors in developer console
- Update to mymail.py to support optional HTML format of outbound email
- Update to genmopeka.py add on to ignore invalid readings from mopeka sensor.
- Fixed issue with latest version of voipms. Install now uses version 0.2.5.
- Added additional parameter checking on add on programs
- Minor update for PowerPact model (removed display of unsupported sensors: current and power)
- Added option in genexercise.conf to start monthly exercise on xth week day of the month (see genexercise.conf in repository for more details)

## V1.19.02 -2024-02-14
- Update for Kohler APM603 support
- Added new commands for EvoLC
- Added Gauges for Current Legs for Evolution Air Cooled
- Added Advanced Setting to check for Load Imbalanced for Evo AC (built in CTs) and External CTs for Evo and Nexus. See "Unbalanced Load Capacity" on Advanced Settings page
- Corrected bug that was introduced in last version that prevented some buttons in the web interface from showing the color as disabled
- Minor error handling update in Fuel Logger thread
- Minor update to controller detection for custom controller models
- Update for 26kw Evo2 air cooled model
- Update to genmonmaint.sh for managed python environments
- update for paho-mqtt version change
- Optimizations for EvoLC current calculations and Nexus exercise time calculations 
- Update to better identify Evolution and Nexus air cooled models
- Update to allow L1 and L2 current to be exported via MQTT and update L1 and L2 gauge nominal values
- Added Outage Recurring Notices option, see Advanced Settings page
- Update to force Enhanced Exercise for known supported controllers
- Minor update to genslack add on for error handling improvements
- Update to outage log processing to prevent invalid fuel usage for outages lasting less than one second

## V1.19.01 -2023-12-06
- Update to genmonmaint.sh to ask about serial connection type on install (thanks @skipfire)
- Corrected issue with genloader to remove check for mopeka library that was replaced
- Fixed issue with 'Force Integer' setting on SNMP add on to convert external tank sensors to integer properly
- Modifications to support Raspberry Pi 5: detect pi model, enabled serial port, for pi5 default port is /dev/ttyAMA0, not /dev/serial0
- Minor update to Briggs and Stratton maintenance alarm definition 
- Update to genmqtt add on to support MTLS
- Update for ComAp controller
- Minor change to the way alarms are displayed for custom controllers
- Updates for better error handling for custom controller
- Add the ability to have minimum delay between short messages (e.g. callmebot signal)
- Minor update for Deepsea controller switch state
- More updates for ComAp controller
- Update to gentankutil to add option to check battery and missed readings. See Add On page to enable this functionality.
- Minor update to error handling of fuel gauge 
- Added new option to return JSON for numerics on MQTT addon genmqtt.py
- Alarm code and log code updates for Nexus AC and Evo LC

## V1.19.00 -2023-11-09
- Updates to genmonmain.sh, startgenmon.sh and genloader.sh for Debian bookworm. 
- Minor update to serialconfig.py to make serial0 instead of serial1 work on bookworm
- Updates to custom controller code to support additional modbus functions (coils and input registers)
- Updated modbusdump to support new modbus functions
- Updated Briggs custom controller support to use modbus function 4 in a more compatible way
- Fixed issue with Alternate Date format option and log page heatmap
- Enhancements to genexercise https://github.com/jgyates/genmon/issues/968 and https://github.com/jgyates/genmon/issues/958
- custom controller updates to support writing values to the controllers via buttons with parameters
- Added daily option to genexercise
- Minor change to how modbus is handled when closing / restarting to prevent lockup on H-100 controller receiving a partial modbus packet
- Update to bookworm mods to support python 3.5
- Minor update to genmonmaint.sh to allow calling from outside the genmon folder
- Update for more fine grained status changes (more email notifications) for H100
- Added the ability to set the time for custom controllers 
- Minor update to gensnmp to compensate for invalid setting in genmon.conf
- Added reading time to Briggs and Stratton custom controller config
- Updated genmopeka.py add on to support more mopeka sensors and stop using old mopeka python library
- Minor update to disable MFA if HTTPS is not enabled
- Corrected with with MQTT Numerics for custom controllers

## V1.18.18 -2023-07-05
- Added new add on program gencallmebot (thanks MichaelB2018)
- Added preliminary support for PowerZone 410 controller
- Modification to allow JSON for Numerics for external temp sensors when using MQTT add on
- Corrected issue with some systems not updating from the About page properly (if you have this issue you may need to update once via ssh to get the fix)
- Update to gensnmp.py to allow integer values to be returned when applicable
- Update to gensnmp,py to support custom controller definitions
- Added advanced setting for alternate date format
- Updated jquery to 3.7 (thanks MichaelB2018)
- Minor update to mytile.py to improve handling of gauges with values out of range
- modified gengpio.py add on to optionally support GPIO signaling for out of range CPU temperature 
- Update for Power Zone 410. 
- Update for custom controller functionality (logs, identity, register labels)
- Minor update to myserial.py to improve error handling and recovery
- Added functionality for custom defined controllers via JSON
- Minor formatting update to web UI spacing to better accommodate custom controllers
- Updated alarm code for Evolution 2.0
- Added genmon.conf entries for using loopback IP address for listen address in server
- Update to current calculation for liquid cooled Evolution
- Update to gensnmp.py to allow user defined SNMP entries
- Fixed issue with page reload after saving service journal 
- Change for external CT gauge display when using gencthat.py add on
- Fixed bug that may prohibit some add on programs from working at the same time
- Added more bounds checking to gentemp.py
- Corrected issue with Settings page not allows Even parity to be set on custom controllers
- Corrected security issue related to ldap login with genserv.py

## V1.18.17 -2023-04-06
- Added feature request to allow external temperature sensors to be displayed as gauges
- Update for horizontal 120 gal tanks in mopeka sensor add on
- update to genmonmaint.sh for noprompt copyfiles (thanks @skipfire)
- Updated tooltip comment
- Added ability to set data rate other than 9600 (for Liquid Cooled Evolution Controllers with 4.5L engine and possibly new custom controllers)
- Updates for Evolution 4.5L models 48k, 60k and 80k (thanks @basshook)
- Updates for unknown alarms for 4.5L controller
- Updates to About page to better handle slower upgrades
- Minor update to gensnmp to allow the disabling of IPv6
- Update to remove unused input registers on Briggs and Stratton

## V1.18.16 -2022-12-06
- Change to allow CPU temp gauge for any linux system
- Update to support version info in Alpine Linux (thanks @gregmac)
- Added new add on program gencustomgpio.py (see https://github.com/jgyates/genmon/wiki/1----Software-Overview#gencustomgpiopy-optional)
- Updated genmqtt to better handle the outage log
- Added site name to short messages for gensms, genpushover and genslack
- Added the ability to send SMS via https://voip.ms (see https://github.com/jgyates/genmon/wiki/1----Software-Overview#gensms_voippy-optional)
- Added additional remote command to reset active alarms for Evolution 2.0 air cooled controllers
- Updated install script to changing cryptography requirements
- Updated icons for new add ons (thanks MichaelB2018)
- Update to attempt to display WiFi signal strength consistent across various network drivers
- Minor update in genloader to better support older distros of Raspbian
- Updated response to remote email commands to avoid email loop problem

## V1.18.15 -2022-09-18
- Correct issue with power graph
- Added priorities parameter to Pushover add on (see add on page for settings)
- Minor update for PowerZone remote start
- Added short notifications for CPU Throttling, CPU cap and CPU undervoltage on pi platforms
- Minor update to JSON for Briggs and Stratton Controller
- Added the ability to set baud rate, stop bits and parity for custom controllers
- Increased wait time on errors for Openweathermap from one to three minutes to reduce log data from filling up during an internet outage
- Formatting changes and pre-commit integration (thanks @rcmurphy/)
- Change to allow CPU temp gauge for any linux system
- Update to support version info in Alpine Linux (thanks @gregmac)

## V1.18.14 -2022-08-21
- Minor update to improve fuel calculations for outages
- Updated serialconfig.py to optionally allow bluetooth to be used with the normal serial port operations.
- Corrected one bug in serialconfig.py
- Minor update to custom controller support to handle failed comms display notice
- Added Mopeka Pro Propane Sensor Add On
- Minor update to better enforce the "Ignore Unknowns" advanced option for Evolution 2.0
- Added outage reporting for custom controllers. See wiki for more details.
- Improved serial error handling for USB devices
- Improved error handling for custom controller comm errors
- Moved add on program files to the addon folder, updated genloader to support this move
- NOTE: This upgrade make take longer to install, please be patient as it is a larger-ish download and install process
- Removed fluids from installing with genloader. To use the genmopeka addon you must manually install fluids via the install script
- Correct issue with power graph
- Added priorities parameter to Pushover add on (see add on page for settings)
- Minor update for PowerZone remote start

## V1.18.13 -2022-07-25
- Minor update for SMTP compatibility (thanks @lps-rocks)
- Minor update to IMAP incoming email handling (thanks @rwskinner)
- Update to allow modbus function code 4 instead of 3 for some customer controller support (thanks @marklitwin)
- Updated alarm code for Evo 2.0
- Updated alarm code for Synergy
- Added support Briggs & Stratton GC-1032 Controller via custom controller method (thanks @marklitwin)
- Minor javascript update to correct security warning (thanks MichaelB2018)
- Code cleanup
- Improved error handing in mymail.py to better support older versions of SSL libraries
- Added run hours in the last year to the maint page. Note that this the last 365 days, not the last calendar year.
- Added option for serial parity on Advanced Settings page for Briggs and Stratton controllers

## V1.18.12 -2022-06-21
- Commented optional enhancements to gengpio.py
- Added the ability to monitor and trigger on genmon socket commands (https://github.com/jgyates/genmon/wiki/Appendix-C--Interfacing-Generator-Monitor-to-External-Applications#extend-genmonpy)
- Added option to change port used for gensnmp
- Service Log improvements (https://github.com/jgyates/genmon/issues/709) thanks @lwbeam
- Update alarm codes for Nexus AC
- Updated gentankdiy with accuracy improvements. Thanks @davisgoodman and @zekyl314, see new wiring diagram https://github.com/jgyates/genmon/wiki/Appendix-L-Adding-a-Propane-Fuel-Gauge-to-Genmon
- Updated alarm codes for Ignition Fault
- Corrected problem when disabling platform stats

## V1.18.11  -2022-04-19
- Update to parse international domains correctly in mymail.py
- Update to allow unicode characters in site name emails on 64 bit systems
- Added support for up to four tanks for DIY gauge type 1
- Added the ability to extend genserv.py (https://github.com/jgyates/genmon/wiki/Appendix-C--Interfacing-Generator-Monitor-to-External-Applications)
- Fix one bug related to MQTT support option "JSON for Numerics"
- Corrected on bug in Maintenance display for Evo Liquid Cooled units
- Added temporary login lockout of maximum failed web login attempts are exceeded. See Advanced settings for parameters.
- Correcting typos (thanks @curtis1757 )

## V1.18.10  -2022-03-23
- Update to correct minor issue with H-Panel and G-Panel systems reading of Engine kW Hours causing a modbus exception.
- Added phase info to support data when registers are submitted
- Update to support correct voltage output for Evolution Air Cooled 3 Phase models
- Corrected problem with Frequency for air cooled models introduced in 1.18.09

## V1.18.09  -2022-03-10
- Update to mymail.py to prevent mail from a category with no recipient from being put in the send queue.
- Update to gengpio.py to address bug that broke gpio functionality
- improved error checking in generator specific modules
- Update to serial logging to include sequence info in error logs

## V1.18.08  -2022-02-25
- Added more validation checking in genpushover.py
- Changed the default value for Strict setting usage for the CT Hat Add on (Default is now off)
- More minor updates for custom controller support and DeepSea Controllers
- Fixed on minor issue for python 2.x transitioning to python 3.x
- Added gencthat.log to the download log command
- Added a button on the maintenance page to download and archive of the log files
- Minor error checking update in genexercise.py
- Corrected numerous spelling errors in displayed strings
- Fixed issue with javascript not displaying all tool tips correctly

## V1.18.07  -2022-02-16
- Added retry capability for short message add ons (gensms, genslack and genpushover). Messages are retried every 2 min for 10 minutes.
- Minor update to add on cleanup code

## V1.18.06  -2022-02-07
- Update for custom controller support to add buttons to the maintenance page
- Genloader update that checks / corrects an issue with the improper version of openweathermap library. This may cause a delay for a few seconds one time while applying this update.
- Corrected rounding inconsistency in temp display (thanks @lps-rocks)
- Update to work around change to kernel handing of raspberry pi throttling status display to compensate for kernel changes (thanks @lps-rocks)
- Update to External CT add on to reduce noise (thanks @skipfire)
- Added option to disable the display of estimated fuel remaining if an external gauge is used and propane fuel is used (thanks @lps-rocks)
- removed throttled_check.py utility for maintenance reasons. This functionality is included in genmon.
- Consolidate common code for displaying status and maintenance information (general housekeeping)

## V1.18.05  -2022-01-28
- Updated gensnmp.py SNMP add on. Improvements for SMIv2 and snmpcheck compliance. **NOTE** SNMP values have changed see the wiki for details on the new values. https://github.com/jgyates/genmon/wiki/1----Software-Overview#gensnmppy-optional
- Normally I would not change the SNMP OIDs as this will impact people who have deployed this plugin, however this update does provide more compatibility with the SNMP standard and now a MIB file is provided.
- The default enterprise ID is now 58399. If you are using the old enterprise ID of 9999 it is recommended (but not required) that you change it to 58399.
- Minor update for custom_controller types.
- Added custom controller for Deep Sea Generator, thanks @Ntampata

## V1.18.04  -2022-01-11
- Upgrade may take a little longer, depending on your raspbian versions due to a new library for SPI devices needs to be installed.
- New Add On for Pintsize.me Raspberry pi HAT for adding external Current Transformers. This allows models without adequate power or current reporting to support a power graph and fuel estimations.
- More Info Here: https://github.com/jgyates/genmon/wiki/1----Software-Overview#gencthatpy-optional
- Fixed minor issue with serialtest.py
- Added support for multiple tanks in gentankutil.py
- Updated Evolution Liquid Cooled Alarm Log code for ignition fault
- Corrected issue with log calendar heat map not showing the current month (thanks MichaelB2018)

## V1.18.03  -2021-12-06
- Fixed issue with exclusive serial port check with older versions of pyserial (pre pyserial v3.3)

## V1.18.02  -2021-12-05
- Fixed bug in set exercise functions for Evo / Nexus related to Python 3

## V1.18.01  -2021-11-24
- Added notification filter options for gensms, gensms_modem, genslack, genpushover, genemail2sms addons. See Add On page to set filter options
- Fixed bug in gensms_modem and custom controller code for python3
- Added optional gauges for WiFi signal strength and Raspberry Pi CPU temperature. Both can be disabled on the advanced settings page.

## V1.18.00  -2021-11-09
- python3 is now the default instead of python2. This upgrade may take longer to install since python3 libraries will need to be installed so please be patient if genmon does not respond immediately after the upgrade. See https://github.com/jgyates/genmon/issues/598 for more details

## V1.17.05  -2021-11-08
- Update to gengpio.py to allow for disabling to GPIO

## V1.17.04  -2021-10-15
- Added support for Evolution 2.0 14kW

## V1.17.03  -2021-10-08
- Added code in serial number lookup to handled invalid serial numbers in web response
- Updated code to ignore specific status codes in Evo 2.0 (Advanced Settings -> Ignore Unknown Values)

## V1.17.02  -2021-08-28
- Corrected bug in MFA web security login

## V1.17.01  -2021-08-01
- Added values for 18kw Evo 2.0 generator, new alarm entry for Evo 2.0 Wiring Error

## V1.17.0  -2021-07-30
- Added extensible method to support new types of generator controllers.

## V1.16.13  -2021-07-10
- Added the ability to print the service log
- Updated alarm code for Service A and Service B due for Evolution
- Updates for two DIY gauges on DIY gauge add on (thanks @speters0)
- Added new alarm code for wiring error

## V1.16.12  -2021-07-01
- Added option to change the GPIO pins used with the add on gengpioin. Change the settings in the gengpioin.conf file.
- Changed the frequency of the firmware update check for Evolution 2.0 to every hours instead of many times per hour. This reduces the chance of invalid notices when communication errors are occurring.
- Update to gentankdiy to optionally support two tanks (see /conf/gentankdiy.conf for details). This applies to the DIY gauge type 1 only. Type 2 still only supports only one gauge.

## V1.16.11  -2021-06-16
- Added option to notify of transfer state changes on H and G Panel controllers. Note: the proper connections from your switch to the controller must be setup for this to work properly.

## V1.16.10  -2021-06-11
- Added gengpio.conf file to set GPIO pins to values other than the default.

## V1.16.09  -2021-05-25
- Corrected bug in web app that displays weather on the lower right. Error occurred if weather reporting was disabled (thanks @speters0)

## V1.16.08  -2021-05-22
- Added restart, reboot and shutdown feature on the advanced page.
- Minor updates for formatting and error reporting

## V1.16.07  -2021-05-19
- Added  engine displacement data Evo2 16kw
- Updated fuel calculation for some Evo2 models

## V1.16.06  -2021-05-10
- Added Advanced Option to allow for a delay in outage notices (Evolution and Nexus only)
- Minor update to UI to correct incorrect display on Nexus controllers when setting the exercise time

## V1.16.05  -2021-04-07
- Minor python 3 updates to myplatform.py
- Fixed bug in short message notifications of low fuel

## V1.16.04  -2021-03-17
- Update for Evolution Synergy to fix frequency values (https://github.com/jgyates/genmon/issues/521)
- Minor update for PowerZone
- Added new alarm code for Evolution

## V1.16.03  -2021-03-03
- Updated fix for modbus file handling (only specific to industrial controllers). Powerzone controllers handle modbus file register access a little differently and this update handles that difference.

## V1.16.02  -2021-03-02
- Corrected bug in H-100, G-Panel and PowerZone modbus file handling

## V1.16.01  -2021-03-01
- Minor update to code that checks for previously installed modules
- Minor update to genloader to check if module is loaded before attempting to load

## V1.16.00  -2021-02-28
- Initial support for Generac PowerZone, log support not currently supported
- Update to genmqtt and gensnmp for powerzone support

## V1.15.20 - 2021-02-26
- Update for gensms add on to allow multiple recipients
- Update for OtherApps/modbusdump.py for modbus TCP support
- Minor tweak to gentankutil for maintenance reasons
- added support for Modbus TCP (existing support for Modbus serial over TCP is still supported also)

## V1.15.19 - 2021-02-10
- Updated mynotify.py to add notifications for software update, low fuel notice, and internal errors (e.g. communication errors etc.). This allows genslack, genpushover, gensms, gensms_modem, gensyslog and genemail2sms to support these additional notices.

## V1.15.18 - 2021-02-05
- Corrected bug in on_disconnect in genmqtt.py (thanks @notjj)
- Updated log entry for Nexus Air Cooled

## V1.15.17 - 2021-01-31
- Added MQTT last will and testament support for notifications of offline client.
- Added IP address in start up message
- Updated power log reduction code to improve situations where power log is filled with zeros
- Added advanced option for H-100 to calculate the output power based on average current, average voltage and power factor.


## V1.15.16 - 2021-01-15
- Added model recognition for Evolution 2.0 24kW  (Thanks @chia9876)
- Made username for web login case insensitive for admin and read only users

## V1.15.15 - 2021-01-11
- Update to allow I2C channel values greater than 2 for gentankdiy

## V1.15.14 - 2021-01-01
- minor Python 3 update
- Change that removes / prevents non ascii from power log or outage log

## V1.15.13 - 2020-12-14
- Remove output voltage display for pre-nexus controllers
- Minor update to genexercise.py to allow exercising when service is due alarm is active
- correct minor bug in in mymail.py

## V1.15.12 - 2020-12-14
- Minor updates to receiving mail for python 3 compatibility
- Minor updates to help with debugging

## V1.15.11 - 2020-11-15
- A new library was added so the restart after the upgrade may take a few seconds longer than ususal
- Improvements for start/stop of programs.
- Added new check to disallow loading multiple instances of any genmon program unless multi_instance option is set to True. see https://github.com/jgyates/genmon/wiki/Appendix-J-Multiple-Instances-of-Genmon for additional details.
- Update in javascript to handle user defined JSON data with null entries
- shutdown cleanup improved for genmqtt.py and gensnmp.py
- removed restart code / while loop in genserv.py that is likely the cause of intermittent corruption of conf file
- Added option to use alternate reading for frequency for Nexus Liquid Cooled units

## V1.15.10 - 2020-11-09
- Added new tank sensor type for gentankdiy.py add on (thanks @curtis1757)
- Misc code optimizations for maintenance purposes
- Fixed bug in shutdown code
- Minor change improve error checking in genlaoder
- Additional error checking for power log entries
- Added new alarm message for Evolution 2

## V1.15.09 - 2020-11-05
- Rounded value written to power log to 3 decimal places (Evolution)
- Corrected issue with email errors relating to RFC2821 (see https://tools.ietf.org/html/rfc2821#section-3.3)
- More improvements to better detect and recover modbus sync issues when using serial over TCP with weak wifi signals
- Improvement in gensnmp.py to clean up on restarts (thanks @liltux)
- Minor cleanup on genmqtt.py
- Cleanup saving of settings web app redirect when using secure login (thanks @curtis1757)
- Additional checks added for weather API city lookup
- gensnmp.py updates to allow an option to not display units for numeric values in SNMP responses, bug fix

## V1.15.08 - 2020-10-27
- Additional parameter validation for values read from conf file
- More recovery / error handling for long latency modbus response

## V1.15.07 - 2020-10-25
- Added new alarm code for Evolution
- Improvement on error recovery on time out errors (mostly occurring on bad wifi connections with serial over TCP)

## V1.15.06 - 2020-10-20
- added python functions to aid in portability (os.path.join)
- Corrected typo in web interface (thanks @danielforster)
- More minor corrections for python 3.x
- Moved location of version info in source tree for maintenance reasons. This required a small change in the software update check code

## V1.15.05 - 2020-10-18
- Added alarm code for Fuse Problem with Evolution Air Cooled
- Reverted to older config file write functions as the new ones did not provide the benefit expected
- Corrected one typo
- Fix for checking for software update bug
- Additional minor fix for python 3.x

## V1.15.04 - 2020-10-16
- Minor update to correct issue with software update check when using python 3.x
- Minor improvements that could help bad wifi when using serial over TCP over wifi
- Update to install script that will make move from python 2.7 to 3.x easier

## V1.15.03 - 2020-10-11
- Minor update to correct issue with writing config file
- Added additional checks to look for corrupt config file and restore the file if corrupted
- Changed some add on fields to hide passwords
- Allow external tank data to be used in calculating time remaining until tank empty
- Correct typos
- Update to gensnmp.py to fix issue with H100 alarm list
- Update to include fuel remaining based on estimated and current load assumptions
- Added Fuel In Tank output on Maintenance page

## V1.15.02 - 2020-10-07
- Minor fix to allow some pre-Nexus models to correctly perform a model lookup

## V1.15.01 - 2020-10-05
- Minor update that changes the format of register and log submissions to comply with RFC 2821 #4.5.3.1.

## V1.15.00 - 2020-10-02
- Implemented fix for Evolution 2 firmware 1.1x
- Added client id parameter for genmqtt add on

## V1.14.33 - 2020-09-28
- Updated myplatform.py to reflects some raspbian updates
- moves some constants around in the modbus code in preparation for future modifications
- Updated gensnmp.py to include OID for H and G Panel alarm list

## V1.14.32 - 2020-09-20
- Added multi-factor authentication to web interface settings

## V1.14.31 - 2020-09-17
- Added ESSID to WiFi platform information
- Updated myplaform.py to detect Pi4 and display CPU temp

## V1.14.30 - 2020-09-11
- Updagte to MQTT support to allow list of strings to be a parameter
- Added advanced parameter to better support weak wifi signals on serial over TCP
- Made Evolution 2.0 Ambient temp sensor display respond to Use Metric setting

## V1.14.29 - 2020-09-02
- Added more info to upgrade and communications failure notice emails

## V1.14.28 - 2020-08-31
- Added logout button in top right if using username/password to login to the web interface. Thanks @MichaelB2018
- Made the service journal editable. Thanks @MichaelB2018

## V1.14.27 - 2020-08-29
- Design update in preparation for future updates

## V1.14.26 - 2020-08-19
- Minor modification to gentankutil add on to compensate for changed web login at tankutility.com

## V1.14.25 - 2020-08-19
- Added new alarm code for Nexus Liquid Cooled and Evolution Air Cooled

## V1.14.24 - 2020-08-17
- Corrected bug introduced in V1.14.23 that prevented logging of outages

## V1.14.23 - 2020-08-09
 - Minor update to add on gensnmp (added estimated hours in tank remaining)
 - Added ability to have MQTT topics without spaces in add on genmqtt
 - Added support for DIY fuel gauge (https://github.com/jgyates/genmon/wiki/Appendix-L-Adding-a-Propane-Fuel-Gauge-to-Genmon)
 - Added advanced setting to disallow logging of short outages

## V1.14.22 - 2020-08-03
 - Corrected bug in model lookup code for python 3.x

## V1.14.21 - 2020-08-02
- Updated backup function to include all add on program settings
- Corrected problems with fuel consumption calculation for Evolution
- Added estimated hours remaining in tank for fuel consumption
- Added fuel consumption method for industrial controllers, see https://github.com/jgyates/genmon/wiki/Appendix-H-Monitoring-Fuel-and-Power-Usage
- Added option to display fuel sensor gauge for industrial controllers
- Fixed LDAP bug, thanks @magomez96

## V1.14.20 - 2020-07-30
- Added support for 11kw Nexus that was missing in generator identification

## V1.14.19 - 2020-07-29
- Added new support function to get full register data from the browser. Useful for debugging if email is not working.

## V1.14.18 - 2020-07-24
- Added new advanced setting to extend email retry delay on failed attempt to send emails
- Added reading of two new registers for possible display of new settings (Two Wire Start for Evo)

## V1.14.17 - 2020-07-10
- Added new alarm code for Evo (instantaneous alarm for High Temp)
- Added software update to Monitor->Generator Monitor Stats->Update Available

## V1.14.16 - 2020-07-05
- Added Add-On module for displaying external temperature sensor data from 1 wire interfaces. See https://github.com/jgyates/genmon/wiki/1----Software-Overview#gentemppy-optional
- Corrected problem with ldap3 library reporting not present when it actually is installed

## V1.14.15 - 2020-06-28
- Added more error handling for modbus exceptions
- Added firmware version to Evo log file submissions

## V1.14.14 - 2020-06-18
- Updated Evo AC power calculation based on new data from @sefs85, you can revert to the old method in advanced settings "Use Legacy Power Calculation". Unless you have a 22kw Evolution (which has no CTs install form the factory so it can not read the current) it is recommended that you use this new method. You will likley need to remove any Current Divider or Current Offset settings on the advance page.

## V1.14.13 - 2020-06-16
- Corrected on python3 issue with genloader when attempting to load uninstalled libraries.

## V1.14.12 - 2020-06-02
- Added support for LDAP based login (@skipfire) (see /conf/genmon.conf for settings)

## V1.14.11 - 2020-05-28
- Minor update to fix corrupted genloader.conf, file if it occurs
- updated genmonmaint.sh that will improve crontab update

## V1.14.10 - 2020-05-20
- More updates for Python3
- corrected type in comment in mymodbus.py

## V1.14.09 - 2020-05-18
- Corrected minor issue with startgenmon.sh and python3
- changed command line to be more consistant across options

## V1.14.08 - 2020-05-18
- Updated the logic in the code to detect communication failures to include failed comms on a reboot.
- Corrected python3 install script (@liltux)
- Corrected minor issue with startgenmon.sh and python3

## V1.14.07 - 2020-05-18
- Added advanced setting for userdefined.json path other than the default.

## V1.14.06 - 2020-04-29
- Added error log code for Nexus

## V1.14.05 - 2020-04-18
- Corrected on bug introduced in 1.14.05

## V1.14.04 - 2020-04-18
- Updated MQTT support to allow sending commands to genmon

## V1.14.03 - 2020-02-17
- Updated MQTT support to allow numeric values for Maintenance and Outage related data (Evo/Nexus)

## V1.14.02 - 2020-02-08
- Added SNMP graphic on add on page

## V1.14.01 - 2020-02-02
- Minor change to logic in gensnmp.py to avoid namespace collision
- Correct typo

## V1.14.00 - 2020-02-01
- Added SNMP Add On. See https://github.com/jgyates/genmon/wiki/1----Software-Overview#gensnmppy-optional for details
- Changed a few labels of exported JSON data to better support SNMP and avoid namespace conflicts. There is a small chance this could effect some MQTT users depending on how deeply you have relied on namespace paths.
- Added option to send an email if a software update is available. This can be disabled on the settings page.
- Note: The update may take slightly longer since a new library has to be installed during the update process.

## V1.13.38 - 2020-01-17
- Changed text to "Inspect Battery" for Nexus models

## V1.13.37 - 2020-01-16
- Workaround for bug in gauge display for Safari mobile browsers

## V1.13.36 - 2020-01-11
- Corrected bug in reporting of weather (rain and snow in last 1 or 3 hours)

## V1.13.35 - 2020-01-09
- Added SMTP Auth Disable configuration setting

## V1.13.34 - 2020-01-09
- Corrected fuel calculation issue for NG systems

## V1.13.33 - 2019-12-18
- Added new alarm data for Evolution 2.0

## V1.13.32 - 2019-11-16
- Added new alarm log entry for Nexus

## V1.13.31 - 2019-11-14
- Added alarm code for "Battery Problem"

## V1.13.30 - 2019-11-03
- Update to allow outage log to display 100 instead of 50 entries

## V1.13.29 - 2019-08-20
- Fixed a few typos

## V1.13.28 - 2019-07-20
- Minor update to gentankutil.py
- Added add-on for Amazon Alexa

## V1.13.27 - 2019-07-20
- Updated icon on add-on page
- Added fuel metric to Maintenance page for models that support fuel monitoring

## V1.13.26 - 2019-07-19
- Added email notification for Evolution 2 firmware

## V1.13.25 - 2019-07-12
- Added initial support for fuel consumption for Evolution Air Cooled Natural Gas units. Note: NG 30 day fuel consumption is located on the maintenance page. Fuel gauge is supported for NG.

## V1.13.24 - 2019-07-10
- Added URL to logout if using secure web settings: https://addressofpi/logout

## V1.13.23 - 2019-07-07
- Changes to all unicode comments to be stored in service journal

## V1.13.22 - 2019-07-06
- Added config file options to set nominal line voltage values for non US grids (Evo and Nexus only)

## V1.13.21 - 2019-06-28
- Slight modification to the logic used when detecting the type of alarm for Evolution controllers due to the last alarm code register not updating after a Service Due alarm.

## V1.13.20 - 2019-06-26
- Added option "Ignore Unknown Values" that will ignore unknown values of modbus register 0001 for Evolution 2.0 controllers. This setting is in the advanced section in the web interface.

## V1.13.19 - 2019-06-25
- Added more logging for better diagnostics when fatal errors occur (e.g. invalid serial port specified)
- Corrected one problem with invalid file name for log file when sending logs

## V1.13.18 - 2019-06-19
- Fixed problem in gentankutil.py

## V1.13.17 - 2019-06-19
- Added support for external fuel tank API for tankutility.com propane fuel monitor

## V1.13.16 - 2019-06-16
- Changed warning message when power log is reaching size limit
- Displayed estimated fuel on the Maintenance page on EvoLC diesel units that support fuel sensor
- Added power log file size details to Monitor page

## V1.13.15 - 2019-06-15
- Corrected problem logging with gengpioin.py

## V1.13.14 - 2019-06-14
- Corrected problem with gengpioin.py and gengpio.py that were introduced in V1.13.08

## V1.13.13 - 2019-06-11
- Updated default values for current calculation for Evolution Liquid Cooled
- Added option in serial library for seven data bits (current unused in this project)
- Corrected minor issue in mail library when used in stand alone mode

## V1.13.12 - 2019-05-22
- Added low bandwidth page: http://IPADDRESS:8000/low

## V1.13.11 - 2019-05-20
- Fix that will hopefully correct issues when upgrading from 1.13.07 or earlier

## V1.13.10 - 2019-05-19
- Increased delay when copying files during upgrades from 1.13.07 or earlier. This should not effect upgrades that are after V1.13.07

## V1.13.09 - 2019-05-12
- Created delay after file copy to allow file to settle before restarting on first restart after upgrade.

## V1.13.08 - 2019-05-08
- To be extra safe, please perform a backup on your data before installing the update as some files will be moved during the upgrade
- Added alarm codes for Nexus
- Update to support multiple genmon instances
- move all working copies of conf files from /etc/ to /etc/genmon/
- moved kwlog.txt, outage.txt and service journal data file from ./genmon to /etc/genmon/
- Added new command line options to most programs to pass in full path to config files
- Added TCP port command line option to ClientInterface.py
- updates to the wiki
- modified command line options for genmonmaint.sh to support alternate config locations. See https://github.com/jgyates/genmon/wiki/1----Software-Overview#genmonmaintsh for details

## V1.13.07 - 2019-05-03
- Fixed bug in genexercise.py that prevented a "Start/Transfer" exercise cycle from stoping

## V1.13.06 - 2019-05-03
- Fixed problem with Nexus controllers not properly showing "Start and Transfer" button in web interface
- Modified Enhanced Exercise add on program to support Nexus controllers

## V1.13.05 - 2019-05-03
- Corrected typo in gengpio.py
- Added additional error checking in genmon.js

## V1.13.04 - 2019-05-01
- Corrected display anomaly in web UI

## V1.13.03 - 2019-04-30
- Removed the ability to set quiet mode for Nexus and Air Cooled Evolution as this does not appear to be supported in the firmware.
s
## V1.13.02 - 2019-04-26
- Improved startup error handling to better respond if there are serial issues preventing the software from identifying the controller

## V1.13.01 - 2019-04-22
- Corrected one typo
- Added code for debugging purposes

## V1.13.00 - 2019-04-20
- Added Add On for Email to SMS support

## V1.12.33 - 2019-04-17
- Support for Evolution Liquid Cooled Three phase

## V1.12.32 - 2019-03-30
- Added H-100 and G-Panel Regulator, Governor and Engine data
- Added new alarm code for Nexus

## V1.12.31 - 2019-03-29
- Added more register reads in H and G Panel controller (need register submissions to complete adding more data to UI)
- Corrected bug in /OtherApps/modbusdump.py
- Update for 2008 model Pre-Nexus controllers (i.e. made in 2008 and do not have Nexus printed on them). Previously these controllers were not supported. See https://github.com/jgyates/genmon/wiki/Appendix-D-Known-Issues item 6 for more details.

## V1.12.30 - 2019-03-20
- H and G Panel update to address log responsiveness

## V1.12.29 - 2019-03-19
- Add user defined URL to email messages (see advanced page)
- Modified H-100 email format to include explanation of email

## V1.12.28 - 2019-03-18
- Update for H and G Panel remote start / stop commands

## V1.12.27 - 2019-03-15
- Corrected problem with genercise.py to reduce unneeded writing to log file.

## V1.12.26 - 2019-03-12
- Initial support for HTS, MTS, STS transfer switches for H-Panel and G-Panel controllers

## V1.12.25 - 2019-03-10
- Added the ability to use floating point values for run hours in the service journal

## V1.12.24 - 2019-03-08
- Remove Line State for G Panel and H Panel if Smart Transfer Switch option is enabled

## V1.12.23 - 2019-03-06
- Minor update to email password validation
- Change to allow test email to be sent without a password
- Added option in Evolution Enhanced Exercise Add On to allow use of generator time instead of system time.

## V1.12.22 - 2019-03-02
- Fix bug in H-Panel code that was introduced with V1.12.21

## V1.12.21 - 2019-02-25
- Added Service Journal for creating a user journal of service and repair activities
- Modified backup to  include the Service Journal.
- Added new Add On functionality for enhanced exercise features (Transfer Exercise). This is available for Evolution Controllers only.
- Updated gengpio.py to add GPIO pins for Monitor Health and Internet Connectivity Status

## V1.12.20 - 2019-02-24
- Updated alarm data for H-Panel for Emergency Stop

## V1.12.19 - 2019-02-21
- Added sender name in email settings
- Fixed test email functional to support disabling TLS

## V1.12.18 - 2019-02-08
- Added battery check service due date for EvoAC

## V1.12.17 - 2019-02-07
- Initial update for maintenance log feature. GUI still needs work.
- Corrected the display of the Run/Event log and Alarm log for the H-Panel and G-Panel Industrial controllers. This now displays the logs with the newest entries first.

## V1.12.16 - 2019-02-02
- Removed reset alarm from web interface for EvoAC as more testing is needed on this feature.

## V1.12.15 - 2019-01-25
- Added option to disable TLS encryption

## V1.12.14 - 2019-01-23
- Corrected issue with outage log reporting incorrect fuel usage for outages of zero duration

## V1.12.13 - 2019-01-22
- Added method to generate self signed key instead of using the Flask key by default. This will make Secure WebServer more reliable
- Corrected typo in /conf/gengpioin.conf

## V1.12.12 - 2019-01-21
- Fixed problem with outage notifications in mynotify.py (effects add on programs) introduced in 1.12.2
- Added more info relating to fuel estimation to help in troubleshooting issues.
- Fixed formatting issue with login page for secure web settings
- Improved message in low fuel warning email (only for controllers with fuel estimate calculations)

## V1.12.11 - 2019-01-15
- Added new alarm code for NexusLC

## V1.12.10 - 2019-01-09
- Added entry to outage log for fuel consumption if fuel consumption supported by your generator

## V1.12.9 - 2019-01-06
- Fixed one problem with genloader.py load ordering
- More updates for Python3 support

## V1.12.8 - 2019-01-06
- Updated install script to force pyowm version 2.9.0. Version 2.10 is python 3 only
- Minor update to genmon.js to better convert JSON to HTML

## V1.12.7 - 2019-01-02
- Update for gengpioin.py triggers, added software debounce option to UI
- Minor mod to genserv.py for debugging purposes
- Updated code that returns numeric values for MQTT so JSON is not parsed twice

## V1.12.6 - 2018-12-31
- Added additional debug print for troubleshooting
- Added new field for future features
- Corrected spacing in an existing log entry

## V1.12.5 - 2018-12-28
- Update to allow GPIO Input parameters for pull up/down resistor and GPIO input trigger

## V1.12.4 - 2018-12-28
- Fixed bug with openweathermap icon

## V1.12.3 - 2018-12-27
- Changed link to download openweathermap icon
- Added functionality to mynotify.py for future features

## V1.12.2 - 2018-12-23
- Changed format of JSON for better compatibility with external apps and exporting data
- Minor mods to issue template
- Corrected problem with simulation code
- Added feature to test the email send settings
- Fixed issue with graphic on logs page
- Added run hours in last 30 days on Maintenance page for system that support power log

## V1.12.1 - 2018-12-18
- Added error code for change air filter alarm

## V1.12.0 - 2018-12-13
- Python 3 updates, still recommend using Python 2.7 as it has been tested more, but this update allows for greater compatibility with Python 3.5

## V1.11.35 - 2018-12-13
- Minor update to EvoLC ambient temp sensor (see Unsupported Sensors)
- WIP updates for email test

## V1.11.34 - 2018-12-10
- Added more parameter validation for TankSize
- Updated favicon.ico for web interface
- Added code for future features
- Added fuel consumption polynomials for RG022,RG027,RG032,RG038,RG048

## V1.11.33 - 2018-12-10
- Corrected bug in error handling in mymail.py

## V1.11.32 - 2018-12-09
- Fixed bug in CurrentDivider not accepting a decimal value between 0 and 1

## V1.11.31 - 2018-12-08
- Added SSL/TLS option for MQTT add on program (genmqtt.py)

## V1.11.30 - 2018-12-05
- Created button on About page to download configuration files for backup purposes

## V1.11.29 - 2018-12-02
- Fixed on bug for fuel level reporting

## V1.11.28 - 2018-11-29
- WIP updates for Python3

## V1.11.27 - 2018-11-25
- Added Liquid Cooled Fuel consumption curves for RD015, RD030 and RD050
- Update for low fuel notifications for EvoLC

## V1.11.26 - 2018-11-22
- Added option for EvoLC Diesel to use fuel sensor data for Fuel Gauge

## V1.11.25 - 2018-11-21
- Added Fuel Level Sensor reading for EvoLC Diesel Units on Maintenance page
- Readability updates and fixed typo in comments

## V1.11.24 - 2018-11-14
- Minor update for EvoLC current / power calculation

## V1.11.23 - 2018-11-13
- Minor update to improve EvoAC current reading by reducing erroneous momentary current values.

## V1.11.22 - 2018-11-07
- Minor update to include program run duration time in data submitted in automated feedback error reporting
- Added missing tooltip on advanced page

## V1.11.21 - 2018-11-06
- Added advanced option to subtract fuel form reported fuel estimate. See https://github.com/jgyates/genmon/wiki/Appendix-8-Monitoring-Fuel-and-Power-Usage
- Added email warning when estimated fuel in tank reaches 20% and 10%
- Corrected potential problem with a warning email about the power log being sent multiple times

## V1.11.20 - 2018-11-06
- Updated current calculation algorithm for Evolution Liquid Cooled. See https://github.com/jgyates/genmon/wiki/Appendix-D-Known-Issues for additional details.

## V1.11.19 - 2018-10-31
- Added email notice when communications with controller has been lost (and restored)
- Corrected one minor issue with mynotify.py
- Improvement to H-100 / G-Panel handling of string data
- Update for PowerPack, enabled fuel monitoring (if supported by controller)
- Improved bounds checking on modbus protocol

## V1.11.18 - 2018-10-29
- Initial support for Generac G-Panel Industrial Generators
- Update for H-100 Industrial Generators
- Minor update to Current  / Power calculation on Evolution. This will potentially fix some system that were not reporting Current and Power properly

## V1.11.17 - 2018-10-29
- Removed 'sudo' from wireless stats check

## V1.11.16 - 2018-10-29
- Added advanced (genmon.conf) to use the absolute value of the CT reading when making current calculations.

## V1.11.15 - 2018-10-28
- Optimized fuel and power log file system reads
- Added additional debug prints for troubleshooting Current Output on some systems

## V1.11.14 - 2018-10-27
- Added advanced page for web UI

## V1.11.13 - 2018-10-26
- Minor update for Power Pact, removed Service Due data

## V1.11.12 - 2018-10-25
- Initial support for Evolution Power Pact

## V1.11.11 - 2018-10-23
- Removed Reset Alarm remote command for Nexus Controllers in the web interface. Does not appear to work on Nexus. The command is still there if using ClientInterface.py on the command line if anyone is interested in testing this on a Nexus.
- Non functional modifications to H-100 code to prep for new features.

## V1.11.10 - 2018-10-22
- Minor update to reporting of engine state for H-100
- Update for unit test functions
- Improved format of register submission to facilitate testing
- Fixed one bug introduced in 1.11.9 for Nexus / Evo
- Minor mod to battery gauge, now goes to zero volts instead of 10 on the low end

## V1.11.9 - 2018-10-21
- Updates for H-100
- H-100 Log Entries
- Alarm Acknowledge added
- Updated modbus modules to better support modbus file reads
- Corrected problem with reset alarm command on Evo/Nexus
- Added option to disable power log and current output display

## V1.11.8 - 2018-10-16
- Improvements for genmqtt.py to allow for integer and float values to be passed as JSON strings
- Added option for Smart Transfer Switch. This will disable the weekly exercise and remote start in the UI since the transfer switch will handled this.

## V1.11.7 - 2018-10-13
- Add new remote command to reset the current alarm (see  Maintenance page)
- Fixed bug in power log for H-100, if you experience problems, reset the power log or delete the file kwlog.txt and restart.
- Moved Update Software in the web interface to the About page
- Moved Submit Registers in the web interface to the About page
- Added Submit Log Files button on the About page
- Added change log to the web interface About page

## V1.11.6 - 2018-10-13
- Changed loading method in genloader.py to work around I/O error with Flask library. As a result the output of the flask library is redirected to /dev/null so it will not be displayed on the console. If you started the software manually from the console and then exited the console and attempted to restart from the web UI (with a settings change) the Flask library used by genserv.py would cause an exception (I/O error). This works around this issue.
- Added more error checking / logging in modbus protocol code. This makes serial over TCP more robust.
- Fixed minor issue in genlog.py
- Improved error logging in myclient.py

## V1.11.5 - 2018-10-12
- Removed restart on I/O error in genserv.

## V1.11.4 - 2018-10-11
- Corrected bug in type in genserv.py. Corrects problem with settings page not displaying.

## V1.11.2 - 2018-10-11
- Moved data files to /data directory
- Moved conf files to /conf directory (runtime still expected files in /etc)
- Moved kwlog2csv.py to OtherApps

## V1.11.1 - 2018-10-10
- Added option for smart_transfer_switch in genmon.conf

## V1.11.0 - 2018-10-9
- Added 'Add-On' and 'About' to web interface. 'Add-On' section allows enabling, disabling and setting options for add on programs

## V1.10.14 - 2018-10-8
- Corrected bug in H-100 set time / date function
- Minor updates for parameter checking for add on programs
- Increased delay in genloader.py after stopping and before starting modules on restart

## Changes post 1.10.0
- Added program genslack.py. This program will send notifications via the [Slack](www.slack.com) messaging service. Thanks @naterenbarger for this addition.
- Updated install script to support all add-on program library requirements
- Added support for Evolution 2.0
- Added support for serial over TCP/IP (additional hardware required) See [this page for details](https://github.com/jgyates/genmon/wiki/Appendix-F----Serial-over-IP)
- Added advanced Modbus error handling for H-100 controllers

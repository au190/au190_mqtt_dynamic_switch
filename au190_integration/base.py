from __future__ import annotations

from typing import TYPE_CHECKING, Any
import copy
import datetime
import json
import logging
import os

from homeassistant.components import mqtt
from homeassistant.components.mqtt.const import CONF_COMMAND_TOPIC
from homeassistant.components.mqtt.models import ReceiveMessage
from homeassistant.core import callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util
from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.helpers.entity import ToggleEntity as _BaseClass
else:
    _BaseClass = object

JSON_FILE = "_data.json"
JSON_DIR = "au190"

_LOGGER = logging.getLogger(__name__)


class Au190_Base(_BaseClass):
    """Shared AU190 logic for both MqttSwitch and MqttLight."""

    def _init_au190(self, config: dict[str, Any]) -> None:
        # au190
        self._command_topic: str = config.get(CONF_COMMAND_TOPIC, "")
        self._cmd_idx: str | None = self.extract_data(1, self._command_topic)

        # Validate extracted command topic data
        if not self._cmd_idx:
            _LOGGER.error("Could not extract relay index from command_topic: [%s]", self._command_topic, )

        self._filename: str | None = None  # Store local data.
        self._pulseTime: int = -1          # Force to update at the first time. Pulsetime from the device, this value is already set and confirmed.

        self._scheduler_fc: list[Any] = []
        self._attrs: dict[str, Any] = {}

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return built-in and custom attributes."""
        attrs = dict(super().extra_state_attributes or {})
        attrs.update(copy.deepcopy(self._attrs))
        return attrs

    # ---------------------------------------------------------------------------------------------------------
    # ---------------------------------------------------------------------------------------------------------
    # Subscribe to extra topic.
    async def async_added_to_hass(self) -> None:
        """Run when entity is about to be added to hass."""
        # First, let the parent MqttSwitch/MqttLight subscribe to state_topic & availability_topic
        await super().async_added_to_hass()

        self.hass.data.setdefault(DOMAIN, set()).add(self)

        # Init local saved info.
        my_dir = self.hass.config.path(JSON_DIR)
        self._filename = os.path.join(my_dir, f"{self.entity_id}{JSON_FILE}")
        await self.hass.async_add_executor_job(os.makedirs, my_dir, 0o777, True)
        await self._load_from_file()
        self._attrs.setdefault("i", {})

        '''
        Handle new MQTT state messages
        
        # Tasmota hardware
        tele/basic/STATE = {"Time":"2021-05-03T12:55:13","Uptime":"0T03:20:12","UptimeSec":12012,"Heap":24,"SleepMode":"Dynamic","Sleep":50,"LoadAvg":19,"MqttCount":1,"POWER":"OFF","Wifi":{"AP":1,"SSId":"Roby","BSSId":"84:16:F9:D3:3C:80","Channel":2,"RSSI":60,"Signal":-70,"LinkCount":1,"Downtime":"0T00:00:06"}}
        stat/basic/STATUS5 = {"StatusNET":{"Hostname":"basic-5911","IPAddress":"192.168.2.45","Gateway":"192.168.2.1","Subnetmask":"255.255.255.0","DNSServer":"192.168.2.190","Mac":"B4:E6:2D:3A:B7:17","Webserver":2,"WifiConfig":4}}
        
        # My special hardware
        {"topic":"tele/perfume/STATE", "POWER4":"OFF","Temperature":25.5,"Humidity":0.0,"Pressure":998.2,"Time":"2026-12-13T20:02:45","Uptime":"00T06:55:11","Cpu":"2","SSId":"Roby","Ip":"192.168.1.91","RSSI":66}
        
        '''
        @callback
        def info_message_received(msg: ReceiveMessage) -> None:
            """Handle incoming extra MQTT messages."""
            _LOGGER.debug("[info_message_received]--> [%s]", msg)

            # I accept only json data.
            try:
                pL_o = json.loads(msg.payload)
            except (json.JSONDecodeError, TypeError):
                return

            if not isinstance(pL_o, dict):
                return

            try:
                updated = False

                if isinstance(pL_o.get("StatusNET"), dict):  # Tasmota
                    ip_addr = pL_o["StatusNET"].get("IPAddress")
                    if ip_addr is not None:
                        self._attrs["i"]["IpAddress"] = ip_addr
                        updated = True

                elif isinstance(pL_o.get("Wifi"), dict):  # Tasmota
                    wifi = pL_o["Wifi"]
                    ssid = wifi.get("SSId")
                    rssi = wifi.get("RSSI")
                    if ssid is not None and rssi is not None:
                        self._attrs["i"]["SSId"] = f"{ssid} ({rssi}%)"
                        updated = True
                    elif ssid is not None:
                        self._attrs["i"]["SSId"] = str(ssid)
                        updated = True

                    if "Uptime" in pL_o:
                        self._attrs["i"]["Uptime"] = pL_o["Uptime"]
                        updated = True
                    if "Time" in pL_o:
                        self._attrs["i"]["Time"] = pL_o["Time"]
                        updated = True

                elif "Ip" in pL_o:  # My special hardware
                    self._attrs["i"]["IpAddress"] = pL_o["Ip"]
                    ssid = pL_o.get("SSId")
                    rssi = pL_o.get("RSSI")
                    if ssid is not None and rssi is not None:
                        self._attrs["i"]["SSId"] = f"{ssid} ({rssi}%)"
                    elif ssid is not None:
                        self._attrs["i"]["SSId"] = str(ssid)

                    if "Uptime" in pL_o:
                        self._attrs["i"]["Uptime"] = pL_o["Uptime"]
                    if "Time" in pL_o:
                        self._attrs["i"]["Time"] = pL_o["Time"]
                    updated = True

                if self._cmd_idx: # PulseTime
                    pt_keys = [f"PulseTime{self._cmd_idx}"]
                    if self._cmd_idx == "1":
                        pt_keys.append("PulseTime")

                    for pt_key in pt_keys:
                        if pt_key in pL_o:
                            pt_val = pL_o[pt_key]
                            if isinstance(pt_val, dict):
                                pt_set = pt_val.get("Set")
                                if "Remaining" in pt_val:
                                    self._attrs["au190"]["Time_Remaining"] = pt_val["Remaining"]
                                    updated = True
                            else:
                                pt_set = pt_val

                            if pt_set is not None:
                                try:
                                    self._pulseTime = int(pt_set)
                                    updated = True
                                    #_LOGGER.debug("[info_message_received] Synced PulseTime for [%s]: %s", self.entity_id, self._pulseTime)
                                except (ValueError, TypeError):
                                    _LOGGER.warning("[info_message_received] Invalid PulseTime value: %s", pt_val)
                            break

                if updated:
                    self.myasync_write_ha_state()

            except Exception as e:
                _LOGGER.error("[info_message_received] Exception: %s", e)

        #
        # Subscribe to one or more extra topics based on command_topic
        #
        extra_topics: list[str] = []
        for topic_type, suffix in (
            ("tele", "STATE"),      # My special hardware
            ("stat", "STATUS5"),    # Tasmota
            ("stat", "RESULT"),     # PulseTime
        ):
            topic = self._build_topic(self._command_topic, topic_type, suffix)
            if topic:
                extra_topics.append(topic)

        #
        for topic in extra_topics:
            self.async_on_remove(
                await mqtt.async_subscribe(self.hass, topic, info_message_received)
            )

        # Retrieve the Tasmota Ip address
        try:
            t_topic = self._build_topic(self._command_topic, "cmnd", "Status")
            if t_topic:
                await mqtt.async_publish(self.hass, t_topic, "5") # Get the Ip Tasmota

            t_topic = self._build_topic(self._command_topic, "cmnd", "state")
            if t_topic:
                await mqtt.async_publish(self.hass, t_topic, "") # Get the info

        except Exception as err:
            _LOGGER.error("[info_message_received] Error msg send [%s]: %s", self._command_topic, err)

    def extract_data(self, fc: int, msg: str) -> str | None:
        """
        Extract data from Tasmota MQTT topic.

        fc = 1 -> cmd_idx (relay index)
            "cmnd/plug_perfume/POWER"       -> "1"
            "cmnd/plug_perfume/POWER3"      -> "3"
            "home/cmnd/plug_perfume/POWER3" -> "3"

        fc = 2 -> PulseTime command topic
            "cmnd/plug_perfume/POWER"       -> "cmnd/plug_perfume/PulseTime1"
            "cmnd/plug_perfume/POWER3"      -> "cmnd/plug_perfume/PulseTime3"
            "home/cmnd/plug_perfume/POWER3" -> "home/cmnd/plug_perfume/PulseTime3"

        fc = 3 -> device_name
            "cmnd/plug_perfume/POWER3"      -> "plug_perfume"
            "home/cmnd/plug_perfume/POWER3" -> "plug_perfume"
            "home/tele/plug_perfume/STATE"  -> "plug_perfume"
            "plug_perfume/cmnd/POWER3"      -> "plug_perfume"
        """
        if not msg or not isinstance(msg, str):
            _LOGGER.error("[extract_data] Error converting topic [%s]", msg)
            return None

        try:
            if fc in (1, 2):
                prefix, sep, suffix = msg.rpartition("/")
                if not sep:
                    _LOGGER.error("[extract_data] Error converting topic [%s]", msg)
                    return None

                if suffix == "POWER":
                    cmd_idx = "1"
                elif suffix.startswith("POWER") and suffix[5:].isdigit():
                    cmd_idx = suffix[5:]
                else:
                    _LOGGER.warning("[extract_data] Topic [%s] does not end with POWER*, cannot extract cmd_idx / PulseTime", msg, )
                    return None

                if fc == 1:
                    return cmd_idx
                return f"{prefix}/PulseTime{cmd_idx}"

            if fc == 3:
                parts = [p for p in msg.split("/") if p]

                # Look for Tasmota prefix (cmnd / stat / tele)
                for idx, part in enumerate(parts):
                    if part in ("cmnd", "stat", "tele"):
                        # Standard: [...]/cmnd/<device>/<cmd>
                        if idx + 2 < len(parts):
                            return parts[idx + 1]
                        # Reversed (%topic%/%prefix%/): [...]/<device>/cmnd/<cmd>
                        if idx == len(parts) - 2 and idx > 0:
                            return parts[idx - 1]

                # Fallback for custom topics without cmnd/stat/tele: [...]/<device>/<cmd>
                if len(parts) >= 3:
                    return parts[-2]

        except Exception as err:
            _LOGGER.error("[extract_data] Error converting topic [%s]: %s", msg, err)

        return None

    def myasync_write_ha_state(self) -> None:
        """
        Force HA to send the status msg
        must be: FMT = '%Y-%m-%dT%H:%M:%S.%f'
        """
        #FMT = '%Y-%m-%dT%H:%M:%S.%f'
        #self._attrs["Time"] = datetime.datetime.now().strftime(FMT)
        self.async_write_ha_state()

    async def _scheduler_wake_up(self, action_time: datetime.datetime) -> None:
        try:
            local_time = dt_util.as_local(action_time)
            _LOGGER.debug("[_scheduler_wake_up]--> [%s] (local: [%s])", action_time, local_time)

            duration: int | None = None
            for entry in self._attrs.get("au190", {}).get("scheduler", []):
                try:
                    start_time = entry["start_time"]
                    starttime = datetime.datetime.strptime(start_time, "%H:%M")
                except (KeyError, ValueError, TypeError) as err:
                    _LOGGER.warning("[_scheduler_wake_up] Invalid entry [%s]: %s", entry, err)
                    continue

                if starttime.hour == local_time.hour and starttime.minute == local_time.minute:
                    duration = self._getDuration(int(entry["duration"]))
                    break

            if duration is not None:
                await self.async_turn_on(duration=duration)
            else:
                _LOGGER.error("[_scheduler_wake_up] Exception: Invalid Time: [%s]", local_time)

        except Exception as e:
            _LOGGER.error("[_scheduler_wake_up] Exception: %s", e)

    async def _setSchedulerTask(self) -> None:
        '''

            {"au190": {
            "status": [],
            "enable_countDown": true,
            "countDown": 20,
            "enable_scheduler": true,
            "scheduler": [{"start_time": "08:32", "duration": 160}, {"start_time": "10:00", "duration": 220}]}}

        '''
        try:
            au190 = self._attrs.get("au190")
            if not isinstance(au190, dict):
                return

            _LOGGER.debug("[_setSchedulerTask]--> [%s]%s", self.entity_id, au190)

            # remove all listeners
            for fc_listener in self._scheduler_fc:
                #_LOGGER.debug("[_setSchedulerTask]-- [%s]", fc_listener)
                fc_listener()
            self._scheduler_fc.clear()

            scheduler = au190.get("scheduler", [])
            if au190.get("enable_scheduler") and isinstance(scheduler, list):
                for entry in scheduler:
                    try:
                        start_time = entry["start_time"]
                        duration_time = datetime.datetime.strptime(start_time, "%H:%M")
                        int(entry["duration"])
                        #_LOGGER.debug("[_setSchedulerTask]--> [%s:%s][%s]", duration_time.hour, duration_time.minute, entry)
                    except (KeyError, ValueError, TypeError) as err:
                        _LOGGER.error("[_setSchedulerTask] Skipping invalid entry [%s]: %s", entry, err)
                        continue

                    fc_listener = async_track_time_change(
                        self.hass,
                        self._scheduler_wake_up,
                        hour=duration_time.hour,
                        minute=duration_time.minute,
                        second=0,
                    )
                    self._scheduler_fc.append(fc_listener)

        except Exception as e:
            _LOGGER.error("[_setSchedulerTask] Exception: %s", e)

    async def async_will_remove_from_hass(self) -> None:
        """Clean up scheduler listeners when entity is removed."""
        self.hass.data.get(DOMAIN, set()).discard(self)
        for fc_listener in self._scheduler_fc:
            fc_listener()
        self._scheduler_fc.clear()
        await super().async_will_remove_from_hass()

    def _read_file_sync(self) -> dict[str, Any]:
        # Sync read
        assert self._filename is not None
        with open(self._filename, encoding="utf-8") as fptr:
            return json.loads(fptr.read())

    def _write_file_sync(self, content: str) -> None:
        assert self._filename is not None
        with open(self._filename, "w", encoding="utf-8") as fptr:
            fptr.write(content)

    def _default_au190(self) -> dict[str, Any]:
        return {
            "status": [],
            "enable_countDown": False,
            "countDown": 0,
            "enable_scheduler": False,
            "scheduler": [],
            "Time_Remaining": 0,
        }

    async def _load_from_file(self) -> None:
        """Load data from a file or initialize defaults."""
        try:
            jsonf = await self.hass.async_add_executor_job(self._read_file_sync)
            if isinstance(jsonf, dict):
                self._attrs.update(jsonf)
            if not isinstance(self._attrs.get("au190"), dict):
                self._attrs["au190"] = self._default_au190()

            _LOGGER.debug("[_load_from_file]--> [%s][%s][%s]", self.entity_id, self._filename, self._attrs.get("au190"))

            await self._setSchedulerTask()

        except (IOError, json.JSONDecodeError):
            # First run or corrupted file: create default au190 structure so _setSchedulerTask won't fail
            self._attrs["au190"] = self._default_au190()
            await self._setSchedulerTask()
        except Exception as e:
            _LOGGER.error("[_load_from_file] Exception: %s", e)

    async def _save_to_file(self, data: dict[str, Any]) -> bool:
        """
        Create json and save it in a file.
        Saves {"au190": data} to the JSON file.
        """
        try:
            if not isinstance(data, dict):
                _LOGGER.error("[_save_to_file] Invalid data type: %s", type(data))
                return False

            scheduler = data.get("scheduler", [])
            if not isinstance(scheduler, list):
                _LOGGER.error("[_save_to_file] 'scheduler' must be a list")
                return False

            # Validate scheduler entries before saving
            for entry in scheduler:
                datetime.datetime.strptime(entry["start_time"], "%H:%M")
                int(entry["duration"])

            content = json.dumps({"au190": data})
            _LOGGER.debug("[_save_to_file]--> [%s][%s][%s]", self.entity_id, self._filename, data)
            await self.hass.async_add_executor_job(self._write_file_sync, content)
            return True
        except Exception as e:
            _LOGGER.error("[_save_to_file] Exception: %s", e)
            return False

    '''
        Tasmota time 0 - infinite
        Force to 0,1 sec

        0 / OFF = disable use of PulseTime for Relay<x>
        1..111 = set PulseTime for Relay<x> in 0.1 second increments
        112..64900 = set PulseTime for Relay<x>, offset by 100, in 1 second increments. Add 100 to desired interval in seconds, e.g., PulseTime 113 = 13 seconds and PulseTime 460 = 6 minutes (i.e., 360 seconds)
    '''
    def _getDuration(self, duration: int) -> int:
        if duration <= 0:
            duration = 1
        return duration

    def _build_topic(
        self,
        input_topic: str,
        topic_type: str,
        suffix: str,
        add_idx: bool = False,
    ) -> str | None:
        """
        Build a Tasmota MQTT topic from a source input_topic.

        Parameters:
            input_topic: Source MQTT topic (e.g. "cmnd/plug_perfume/POWER3").
            topic_type:  Target Tasmota prefix ("cmnd", "stat", or "tele").
            suffix:      Target command or endpoint (e.g. "STATE", "STATUS5", "RESULT", "Status", "PulseTime").
            add_idx:     If True, appends the trailing numeric index from input_topic's command
                         to suffix, or "1" if no index is present.

        Examples:
            _build_topic("cmnd/plug_perfume/POWER", "tele", "STATE")
                -> "tele/plug_perfume/STATE"
            _build_topic("cmnd/plug_perfume/POWER3", "stat", "RESULT")
                -> "stat/plug_perfume/RESULT"
            _build_topic("home/cmnd/plug_perfume/POWER3", "stat", "STATUS5")
                -> "home/stat/plug_perfume/STATUS5"
            _build_topic("plug_perfume/cmnd/POWER3", "cmnd", "Status")
                -> "plug_perfume/cmnd/Status"
            _build_topic("home/plug_perfume/cmnd/POWER3", "tele", "STATE")
                -> "home/plug_perfume/tele/STATE"
            _build_topic("custom/plug_perfume/POWER3", "tele", "STATE")
                -> "tele/plug_perfume/STATE"
            _build_topic("cmnd/plug_perfume/POWER", "cmnd", "PulseTime", True)
                -> "cmnd/plug_perfume/PulseTime1"
            _build_topic("cmnd/plug_perfume/POWER3", "cmnd", "PulseTime", True)
                -> "cmnd/plug_perfume/PulseTime3"
            _build_topic("home/cmnd/plug_perfume/POWER3", "cmnd", "PulseTime", True)
                -> "home/cmnd/plug_perfume/PulseTime3"
            _build_topic("cmnd/plug_perfume/POWER", "cmnd", "Status", False)
                -> "cmnd/plug_perfume/Status"
            _build_topic("invalid", "tele", "STATE")
                -> None
        """
        if (
            not input_topic
            or not isinstance(input_topic, str)
            or not topic_type
            or not suffix
        ):
            _LOGGER.error("[_build_topic] Exception: %s", input_topic)
            return None

        parts = [p for p in input_topic.split("/") if p]
        if not parts:
            return None

        if add_idx:
            last_part = parts[-1]
            stripped = last_part.rstrip("0123456789")
            cmd_idx = last_part[len(stripped):] or "1"
            suffix = f"{suffix}{cmd_idx}"

        for idx, part in enumerate(parts):
            if part in ("cmnd", "stat", "tele"):
                # Standard: [...]/cmnd/<device>/<cmd>
                if idx + 2 < len(parts):
                    return "/".join([*parts[:idx], topic_type, parts[idx + 1], suffix])
                # Reversed (%topic%/%prefix%/): [...]/<device>/cmnd/<cmd>
                if idx == len(parts) - 2 and idx > 0:
                    return "/".join([*parts[: idx - 1], parts[idx - 1], topic_type, suffix])

        # Fallback for custom topics without cmnd/stat/tele: [...]/<device>/<cmd>
        if len(parts) >= 3:
            return f"{topic_type}/{parts[-2]}/{suffix}"

        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """
        Override turn_on to send MQTT PulseTime when countdown or duration is active.

        If I do not have "duration" in fc input new_pulseTime will be the pulseTime set in GUI. (this is a normal switch ON from GUI when the enable_countDown = ON)
        If I        have "duration" in fc input I use that one for new_pulseTime. (if the ON event is coming from scheduler.)

        """
        duration = kwargs.pop("duration", None)

        au190 = self._attrs.get("au190", {})
        enable_countdown = bool(au190.get("enable_countDown", False))

        try:
            countdown_val = int(au190.get("countDown") or 0)
        except (ValueError, TypeError):
            countdown_val = 0

        if duration is not None:
            try:
                new_pulseTime = self._getDuration(int(duration))
            except (ValueError, TypeError):
                new_pulseTime = 0
        elif enable_countdown:
            new_pulseTime = self._getDuration(countdown_val)
        else:
            new_pulseTime = 0  # No countDown, infinite turn ON.

        _LOGGER.debug("[async_turn_on]--> PulseTime:[%s]-->[%s]", self._pulseTime, new_pulseTime)

        if self._pulseTime != new_pulseTime:
            pulseTime_topic = self._build_topic(self._command_topic, "cmnd", "PulseTime", True)
            if pulseTime_topic:
                await mqtt.async_publish(self.hass, pulseTime_topic, str(new_pulseTime))

        # Call parent MqttSwitch/MqttLight async_turn_on (handles command_topic, payload_on, brightness, optimistic mode)
        await super().async_turn_on(**kwargs)


    async def async_au190(self, **kwargs: Any) -> None:
        """

        """
        try:
            _LOGGER.debug("[async_au190]--> [%s]", kwargs)
            fc = int(kwargs["fc"])

            if fc == 1:
                '''
                    
                '''
                pass

            elif fc == 2:
                '''
                    Save data to server  - what we have in the au190 obj will be saved

                    1.  Get data from client
                    2.  Validate and save to file
                    3.  Load data from file
                    4.  Update the attributes local var
                    5.  Sends back to client the new variable and updates the client

                '''
                au190_data = kwargs.get("au190")
                if not isinstance(au190_data, dict):
                    _LOGGER.error("[async_au190] Missing or invalid 'au190' dict for fc=2")
                    return

                # Send PulseTime if countDown has changed.
                old_au190 = self._attrs.get("au190", {})
                try:
                    old_countdown = int(old_au190.get("countDown") or 0)
                except (ValueError, TypeError):
                    old_countdown = 0


                if await self._save_to_file(au190_data):
                    await self._load_from_file()

                    # Send PulseTime if countDown has changed.
                    new_au190 = self._attrs.get("au190", {})
                    new_enable = bool(new_au190.get("enable_countDown", False))
                    try:
                        new_countdown = int(new_au190.get("countDown") or 0)
                    except (ValueError, TypeError):
                        new_countdown = 0

                    if new_enable and old_countdown != new_countdown:
                        new_pulseTime = self._getDuration(new_countdown)
                        if self._pulseTime != new_pulseTime:
                            pulseTime_topic = self._build_topic(self._command_topic, "cmnd", "PulseTime", True)
                            if pulseTime_topic:
                                await mqtt.async_publish(self.hass, pulseTime_topic, str(new_pulseTime))

                    self.myasync_write_ha_state()

            elif fc == 3:
                '''
                    Request info the info [i]
                '''
                t_topic = self._build_topic(self._command_topic, "cmnd", "Status")
                if t_topic:
                    await mqtt.async_publish(self.hass, t_topic, "5") # Get the Ip Tasmota

                t_topic = self._build_topic(self._command_topic, "cmnd", "state")
                if t_topic:
                    await mqtt.async_publish(self.hass, t_topic, "") # Get the info

            elif fc == 4:
                '''
                    Request Time_Remaining
                '''
                t_topic = self._build_topic(self._command_topic, "cmnd", "PulseTime", True)
                if t_topic:
                    await mqtt.async_publish(self.hass, t_topic, "")  # Get the Time_Remaining

        except Exception as e:
            _LOGGER.error("[async_au190] Exception: %s", e)

"""Ableton Live remote control over AbletonOSC (https://github.com/ideoforms/AbletonOSC).

AbletonOSC listens on UDP 11000 and sends replies/updates to UDP 11001.
Queries are request/response on the same OSC address, so we run a small
listener thread and wait for the matching reply.
"""

from __future__ import annotations

import threading
from typing import Any

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient


class AbletonError(RuntimeError):
    pass


class AbletonClient:
    def __init__(self, host: str = "127.0.0.1", send_port: int = 11000, receive_port: int = 11001,
                 timeout: float = 3.0):
        self.timeout = timeout
        self._client = SimpleUDPClient(host, send_port)
        self._replies: dict[str, list[Any]] = {}
        self._events: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

        dispatcher = Dispatcher()
        dispatcher.set_default_handler(self._on_message)
        self._server = ThreadingOSCUDPServer(("0.0.0.0", receive_port), dispatcher)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()

    def _on_message(self, address: str, *args: Any) -> None:
        with self._lock:
            self._replies[address] = list(args)
            event = self._events.get(address)
        if event:
            event.set()

    def send(self, address: str, *args: Any) -> None:
        """Fire-and-forget command."""
        self._client.send_message(address, list(args))

    def query(self, address: str, *args: Any) -> list[Any]:
        """Send a command and wait for the reply on the same address."""
        event = threading.Event()
        with self._lock:
            self._replies.pop(address, None)
            self._events[address] = event
        self._client.send_message(address, list(args))
        if not event.wait(self.timeout):
            raise AbletonError(
                f"No reply from Ableton for {address}. Is Live open with the AbletonOSC "
                "control surface enabled (Preferences > Link/Tempo/MIDI)?"
            )
        with self._lock:
            self._events.pop(address, None)
            return self._replies.get(address, [])

    # ---- transport / song ----

    def ping(self) -> bool:
        try:
            self.query("/live/test")
            return True
        except AbletonError:
            return False

    def get_tempo(self) -> float:
        return float(self.query("/live/song/get/tempo")[0])

    def set_tempo(self, bpm: float) -> None:
        self.send("/live/song/set/tempo", float(bpm))

    def play(self) -> None:
        self.send("/live/song/start_playing")

    def stop(self) -> None:
        self.send("/live/song/stop_playing")

    def fire_scene(self, scene_index: int) -> None:
        self.send("/live/scene/fire", int(scene_index))

    def fire_clip(self, track_index: int, slot_index: int) -> None:
        self.send("/live/clip_slot/fire", int(track_index), int(slot_index))

    def stop_clip(self, track_index: int, slot_index: int) -> None:
        self.send("/live/clip/stop", int(track_index), int(slot_index))

    # ---- tracks / mixing ----

    def get_track_names(self) -> list[str]:
        num = int(self.query("/live/song/get/num_tracks")[0])
        reply = self.query("/live/song/get/track_names", 0, num)
        return [str(n) for n in reply]

    def set_volume(self, track_index: int, volume: float) -> None:
        """volume is Live's normalized 0.0-1.0 (0.85 = 0 dB)."""
        self.send("/live/track/set/volume", int(track_index), float(volume))

    def get_volume(self, track_index: int) -> float:
        return float(self.query("/live/track/get/volume", int(track_index))[1])

    def set_pan(self, track_index: int, pan: float) -> None:
        """pan -1.0 (left) to 1.0 (right)."""
        self.send("/live/track/set/panning", int(track_index), float(pan))

    def set_send(self, track_index: int, send_index: int, value: float) -> None:
        self.send("/live/track/set/send", int(track_index), int(send_index), float(value))

    def set_mute(self, track_index: int, mute: bool) -> None:
        self.send("/live/track/set/mute", int(track_index), 1 if mute else 0)

    def set_solo(self, track_index: int, solo: bool) -> None:
        self.send("/live/track/set/solo", int(track_index), 1 if solo else 0)

    # ---- clips (warp / pitch) ----

    def set_clip_warping(self, track_index: int, slot_index: int, warping: bool) -> None:
        self.send("/live/clip/set/warping", int(track_index), int(slot_index), 1 if warping else 0)

    def set_clip_pitch(self, track_index: int, slot_index: int, semitones: int) -> None:
        self.send("/live/clip/set/pitch_coarse", int(track_index), int(slot_index), int(semitones))

    def get_clip_names(self, track_index: int, num_slots: int = 8) -> list[str | None]:
        names: list[str | None] = []
        for slot in range(num_slots):
            try:
                has_clip = self.query("/live/clip_slot/get/has_clip", track_index, slot)
                if has_clip and has_clip[-1]:
                    reply = self.query("/live/clip/get/name", track_index, slot)
                    names.append(str(reply[-1]))
                else:
                    names.append(None)
            except AbletonError:
                names.append(None)
        return names

    # ---- devices ----

    def get_devices(self, track_index: int) -> list[str]:
        reply = self.query("/live/track/get/devices/name", int(track_index))
        return [str(n) for n in reply[1:]]  # first arg echoes the track index

    def get_device_parameters(self, track_index: int, device_index: int) -> list[dict]:
        names = self.query("/live/device/get/parameters/name", int(track_index), int(device_index))[2:]
        values = self.query("/live/device/get/parameters/value", int(track_index), int(device_index))[2:]
        mins = self.query("/live/device/get/parameters/min", int(track_index), int(device_index))[2:]
        maxs = self.query("/live/device/get/parameters/max", int(track_index), int(device_index))[2:]
        params = []
        for i, name in enumerate(names):
            params.append({
                "index": i,
                "name": str(name),
                "value": values[i] if i < len(values) else None,
                "min": mins[i] if i < len(mins) else None,
                "max": maxs[i] if i < len(maxs) else None,
            })
        return params

    def set_device_parameter(self, track_index: int, device_index: int, param_index: int, value: float) -> None:
        self.send("/live/device/set/parameter", int(track_index), int(device_index), int(param_index), float(value))

    # ---- convenience ----

    def session_state(self) -> dict:
        tempo = self.get_tempo()
        tracks = []
        for i, name in enumerate(self.get_track_names()):
            try:
                devices = self.get_devices(i)
            except AbletonError:
                devices = []
            try:
                volume = self.get_volume(i)
            except AbletonError:
                volume = None
            tracks.append({"index": i, "name": name, "devices": devices, "volume": volume})
        return {"tempo": tempo, "tracks": tracks}

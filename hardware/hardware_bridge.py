"""
hardware/hardware_bridge.py
============================
Python serial bridge between the GestoBot V2 dashboard and the Arduino.

The Arduino sends:
  P,<pitch_deg>,<roll_deg>,<yaw_deg>,<touch1>,<touch2>\n

Python sends back (when servo targets change):
  <S1,S2,S3,S4,S5>\n   (5 SG90 angles, 0-180)

Usage
-----
  from hardware.hardware_bridge import HardwareBridge
  bridge = HardwareBridge(port="COM3", baud=115200)
  bridge.start()                    # non-blocking background thread
  bridge.send_servos([90,90,90,90,0])
  data = bridge.latest_glove_data   # dict: pitch, roll, yaw, touch1, touch2
  bridge.stop()
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path

try:
    import serial
    import serial.tools.list_ports
    _HAS_SERIAL = True
except ImportError:
    _HAS_SERIAL = False
    logging.warning("pyserial not installed — hardware bridge running in DEMO mode.")

log = logging.getLogger("HardwareBridge")
logging.basicConfig(level=logging.INFO)


class HardwareBridge:
    """
    Bidirectional serial link to the Arduino.

    Thread-safe: a background thread reads MPU6050 telemetry continuously;
    the main thread (or FastAPI WS handler) can call send_servos() at any time.
    """

    # Regex for incoming Arduino line: P,pitch,roll,yaw,touch1,touch2
    _PACKET_RE = re.compile(
        r"^P,(-?\d+\.?\d*),(-?\d+\.?\d*),(-?\d+\.?\d*),([01]),([01])$"
    )

    def __init__(
        self,
        port: str | None = None,
        baud: int = 115200,
        timeout: float = 0.1,
    ) -> None:
        self.port    = port or self._auto_detect_port()
        self.baud    = baud
        self.timeout = timeout

        self._serial: serial.Serial | None = None
        self._thread: threading.Thread | None = None
        self._running = False
        self._lock    = threading.Lock()

        # Latest readings — updated by background thread
        self.latest_glove_data: dict = {
            "pitch": 0.0, "roll": 0.0, "yaw": 0.0,
            "touch1": False, "touch2": False,
            "connected": False,
        }
        # Latest servo command last sent (for display / logging)
        self.last_servo_cmd: list[int] = [90, 90, 90, 90, 0]

    # ── Public API ─────────────────────────────────────────────────────────────

    def start(self) -> bool:
        """Open serial port and start background reader thread. Returns True on success."""
        if not _HAS_SERIAL:
            log.warning("Running in DEMO mode — no serial.")
            self._start_demo_thread()
            return False

        if not self.port:
            log.error("No Arduino port found. Connect device and set COM port.")
            self._start_demo_thread()
            return False

        try:
            self._serial = serial.Serial(
                port=self.port, baudrate=self.baud,
                timeout=self.timeout, write_timeout=0.5
            )
            time.sleep(2)  # wait for Arduino to reset after DTR
            self._serial.reset_input_buffer()
            log.info(f"Serial opened on {self.port} @ {self.baud} baud")
        except Exception as e:
            log.error(f"Could not open {self.port}: {e}")
            self._start_demo_thread()
            return False

        self._running = True
        self._thread = threading.Thread(target=self._reader_loop, daemon=True, name="ArduinoReader")
        self._thread.start()
        return True

    def stop(self) -> None:
        """Stop background thread and close serial port."""
        self._running = False
        if self._thread:
            self._thread.join(timeout=2)
        if self._serial and self._serial.is_open:
            self._serial.close()
            log.info("Serial port closed.")

    def send_servos(self, angles: list[int]) -> None:
        """
        Send servo angles to the Arduino.
        angles: list of 5 ints in range 0-180 [base, shoulder, elbow, wrist, gripper]
        """
        angles = [max(0, min(180, int(a))) for a in angles]
        self.last_servo_cmd = angles
        cmd = f"<{','.join(map(str, angles))}>\n"
        with self._lock:
            if self._serial and self._serial.is_open:
                try:
                    self._serial.write(cmd.encode())
                except Exception as e:
                    log.error(f"Serial write error: {e}")

    # ── Background reader ──────────────────────────────────────────────────────

    def _reader_loop(self) -> None:
        """Reads lines from Arduino and parses IMU packets."""
        while self._running:
            try:
                if self._serial and self._serial.is_open:
                    raw = self._serial.readline().decode("utf-8", errors="replace").strip()
                    if raw:
                        self._parse_line(raw)
            except Exception as e:
                log.warning(f"Read error: {e}")
                time.sleep(0.2)

    def _parse_line(self, line: str) -> None:
        m = self._PACKET_RE.match(line)
        if m:
            p, r, y, t1, t2 = m.groups()
            self.latest_glove_data.update({
                "pitch":     float(p),
                "roll":      float(r),
                "yaw":       float(y),
                "touch1":    t1 == "1",
                "touch2":    t2 == "1",
                "connected": True,
            })
        else:
            log.debug(f"Arduino RAW: {line}")

    # ── Demo mode (no hardware) ────────────────────────────────────────────────

    def _start_demo_thread(self) -> None:
        """Generates fake MPU6050 data for testing without hardware."""
        import math, random
        self._running = True
        t = threading.Thread(target=self._demo_loop, daemon=True, name="DemoGlove")
        t.start()
        self._thread = t
        log.info("DEMO mode: generating synthetic glove data.")

    def _demo_loop(self) -> None:
        import math, random
        t = 0.0
        while self._running:
            pitch = 30 * math.sin(t * 0.7)
            roll  = 45 * math.cos(t * 0.5)
            yaw   = 80 * math.sin(t * 0.3)
            self.latest_glove_data.update({
                "pitch": round(pitch, 2),
                "roll":  round(roll, 2),
                "yaw":   round(yaw, 2),
                "touch1": random.random() < 0.05,
                "touch2": False,
                "connected": False,  # shows DEMO in UI
            })
            t += 0.05
            time.sleep(0.05)

    # ── Utility ────────────────────────────────────────────────────────────────

    @staticmethod
    def _auto_detect_port() -> str | None:
        """Try to find the Arduino COM port automatically."""
        if not _HAS_SERIAL:
            return None
        for p in serial.tools.list_ports.comports():
            desc = (p.description or "").lower()
            if any(kw in desc for kw in ["ch340", "arduino", "uno", "usb-serial"]):
                log.info(f"Auto-detected Arduino on {p.device}: {p.description}")
                return p.device
        return None

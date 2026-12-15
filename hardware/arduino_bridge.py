# Arduino Serial Bridge - CSV Protocol
try:
    import serial
    _HAS_SERIAL = True
except ImportError:
    serial = None
    _HAS_SERIAL = False
    print("⚠️ pyserial not installed — Arduino bridge disabled (pip install pyserial)")
import time
from typing import Optional, Tuple
try:
    # Package mode: run as `python -m GestoBot.main.app` from the parent dir
    from ..main.config import (
        ARDUINO_PORT, ARDUINO_BAUD, SERIAL_TIMEOUT,
        MPU_SMOOTHING_ALPHA, MPU_CALIBRATION_SAMPLES,
        SHOW_SERIAL_DEBUG, SIMULATION_MODE
    )
except ImportError:
    # Root mode: run from the GestoBot folder (web server, tests)
    from main.config import (
        ARDUINO_PORT, ARDUINO_BAUD, SERIAL_TIMEOUT,
        MPU_SMOOTHING_ALPHA, MPU_CALIBRATION_SAMPLES,
        SHOW_SERIAL_DEBUG, SIMULATION_MODE
    )

class ArduinoSerialBridge:
    """
    Arduino Serial Bridge - CSV Protocol
    
    Arduino sends: "45.2,90.1,60.5,30.0,1\n" (roll,pitch,yaw,wrist,touch)
    Python sends: "45,90,60,30,0\n" (base,shoulder,elbow,wrist,gripper)
    """
    
    def __init__(self):
        self.serial_port = None  # Optional[serial.Serial] when pyserial is installed
        self.connected = False
        
        # Smoothed sensor values
        self.roll = 0.0
        self.pitch = 0.0
        self.yaw = 0.0
        self.wrist = 0.0
        self.touch = False
        
        # Calibration offsets
        self.roll_offset = 0.0
        self.pitch_offset = 0.0
        self.yaw_offset = 0.0
        self.wrist_offset = 0.0
        
    def connect(self) -> bool:
        """Connect to Arduino"""
        if not _HAS_SERIAL:
            print("⚠️ pyserial not installed — cannot connect to Arduino")
            return False
        # FIX 4: Skip connection in simulation mode
        if SIMULATION_MODE:
            print("⚠️ SIMULATION_MODE enabled - skipping Arduino connection")
            return False
        
        try:
            self.serial_port = serial.Serial(
                ARDUINO_PORT,
                ARDUINO_BAUD,
                timeout=SERIAL_TIMEOUT
            )
            time.sleep(2)  # Wait for Arduino reset
            self.connected = True
            print(f"✅ Connected to Arduino on {ARDUINO_PORT}")
            return True
        except Exception as e:
            print(f"❌ Failed to connect to Arduino: {e}")
            self.connected = False
            return False
    
    def calibrate(self, samples: int = MPU_CALIBRATION_SAMPLES):
        """Calibrate by averaging samples in neutral position"""
        if not self.connected:
            return
        
        print(f"Calibrating MPU6050... Keep glove in neutral position")
        roll_sum = pitch_sum = yaw_sum = wrist_sum = 0.0
        valid_samples = 0  # FIX 2: Track actual valid samples
        
        for i in range(samples):
            data = self.read_raw()
            if data:
                roll_sum += data[0]
                pitch_sum += data[1]
                yaw_sum += data[2]
                wrist_sum += data[3]
                valid_samples += 1
            time.sleep(0.01)
        
        # FIX 2: Divide by actual count, not requested count
        if valid_samples > 0:
            self.roll_offset = roll_sum / valid_samples
            self.pitch_offset = pitch_sum / valid_samples
            self.yaw_offset = yaw_sum / valid_samples
            self.wrist_offset = wrist_sum / valid_samples
            
            print(f"✅ Calibration complete ({valid_samples}/{samples} samples): "
                  f"roll={self.roll_offset:.1f}, pitch={self.pitch_offset:.1f}, "
                  f"yaw={self.yaw_offset:.1f}, wrist={self.wrist_offset:.1f}")
        else:
            print(f"⚠️ Calibration failed - no valid samples received")
    
    def read_raw(self) -> Optional[Tuple[float, float, float, float, bool]]:
        """
        Read one line from Arduino, parse CSV
        
        Returns:
            (roll, pitch, yaw, wrist, touch) or None
        """
        if not self.connected or not self.serial_port:
            return None
        
        try:
            # FIX 1: Drain buffer to avoid stale data
            while self.serial_port.in_waiting > 100:  # If buffer has >100 bytes, drain old data
                self.serial_port.readline()
            
            if self.serial_port.in_waiting > 0:
                line = self.serial_port.readline().decode('utf-8').strip()
                
                if SHOW_SERIAL_DEBUG:
                    print(f"Serial RX: {line}")
                
                # Parse CSV: "45.2,90.1,60.5,30.0,1"
                parts = line.split(',')
                if len(parts) == 5:
                    roll = float(parts[0])
                    pitch = float(parts[1])
                    yaw = float(parts[2])
                    wrist = float(parts[3])
                    touch = bool(int(parts[4]))
                    return (roll, pitch, yaw, wrist, touch)
        except Exception as e:
            if SHOW_SERIAL_DEBUG:
                print(f"Serial read error: {e}")
        
        return None
    
    def update(self) -> dict:
        """
        Read and smooth MPU6050 data
        
        Returns:
            dict with roll, pitch, yaw, wrist, touch
        """
        data = self.read_raw()
        
        if data:
            # Apply calibration offsets
            raw_roll = data[0] - self.roll_offset
            raw_pitch = data[1] - self.pitch_offset
            raw_yaw = data[2] - self.yaw_offset
            raw_wrist = data[3] - self.wrist_offset
            
            # Exponential smoothing
            alpha = MPU_SMOOTHING_ALPHA
            self.roll = alpha * raw_roll + (1 - alpha) * self.roll
            self.pitch = alpha * raw_pitch + (1 - alpha) * self.pitch
            self.yaw = alpha * raw_yaw + (1 - alpha) * self.yaw
            self.wrist = alpha * raw_wrist + (1 - alpha) * self.wrist
            
            # Touch sensor (digital, no smoothing)
            self.touch = data[4]
        
        return {
            'roll': self.roll,
            'pitch': self.pitch,
            'yaw': self.yaw,
            'wrist': self.wrist,
            'touch': self.touch
        }
    
    def send_command(self, base: int, shoulder: int, elbow: int, wrist: int, gripper: int):
        """
        Send servo angles to Arduino as CSV
        
        Args:
            base, shoulder, elbow, wrist, gripper: Servo angles (0-180)
        
        Sends: "45,90,60,30,0\n"
        """
        if not self.connected or not self.serial_port:
            return
        
        try:
            # FIX 5: Real newline, not escaped \n
            cmd = f"{base},{shoulder},{elbow},{wrist},{gripper}\n"
            self.serial_port.write(cmd.encode('utf-8'))
            
            if SHOW_SERIAL_DEBUG:
                print(f"Serial TX: {cmd.strip()}")
        
        except serial.SerialException as e:
            # FIX 3: Auto-reconnect on serial error
            print(f"⚠️ Serial write error: {e}")
            print("Attempting to reconnect...")
            self.connected = False
            if self.connect():
                print("✅ Reconnected, retrying command...")
                try:
                    self.serial_port.write(cmd.encode('utf-8'))
                except:
                    print("❌ Retry failed")
        
        except Exception as e:
            print(f"Serial write error: {e}")
    
    def disconnect(self):
        """Close serial connection"""
        if self.serial_port:
            self.serial_port.close()
            self.connected = False
            print("Disconnected from Arduino")

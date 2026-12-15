# Global application state
from dataclasses import dataclass, field
from queue import Queue
from typing import Optional, Any
import time
from ..main.config import SERVO_GRIPPER_MIN, VISION_INTERVAL

@dataclass
class ArmState:
    """Current arm joint angles"""
    base: float = 90.0
    shoulder: float = 90.0
    elbow: float = 90.0
    wrist: float = 90.0
    gripper: float = field(default_factory=lambda: float(SERVO_GRIPPER_MIN))  # Uses config value
    
    def to_dict(self):
        return {
            'base': self.base,
            'shoulder': self.shoulder,
            'elbow': self.elbow,
            'wrist': self.wrist,
            'gripper': self.gripper
        }

@dataclass
class VisionContext:
    """Latest vision analysis from Llama Scout"""
    objects_detected: list = field(default_factory=list)
    placement_status: str = ""
    safety_alert: str = ""
    last_update: float = 0.0
    
    def is_stale(self, max_age: float = VISION_INTERVAL) -> bool:
        """Check if vision data is stale (uses VISION_INTERVAL from config)"""
        return (time.time() - self.last_update) > max_age

@dataclass
class AppState:
    """Global application state"""
    # Lifecycle
    running: bool = True
    paused: bool = False
    simulation_mode: bool = True
    
    # Arm state
    arm: ArmState = field(default_factory=ArmState)
    target_arm: ArmState = field(default_factory=ArmState)  # For smooth interpolation
    
    # Vision
    vision: VisionContext = field(default_factory=VisionContext)
    latest_frame: Optional[Any] = None  # Cached camera frame (thread-safe)
    
    # Recording
    is_recording: bool = False
    is_playing_back: bool = False
    current_recording: list = field(default_factory=list)
    
    # Session metrics
    session_start: float = 0.0
    commands_executed: int = 0
    successful_placements: int = 0
    safety_pauses: int = 0
    
    # UI
    status_message: str = "Ready"
    status_timer: float = 0.0
    last_speech: str = ""
    
    # Queues
    voice_queue: Queue = field(default_factory=Queue)
    ai_response_queue: Queue = field(default_factory=Queue)
    
    def set_status(self, message: str, duration: float = 3.0):
        """Set temporary status message"""
        self.status_message = message
        self.status_timer = time.time() + duration
    
    def update_status(self):
        """Clear status if expired"""
        if self.status_timer > 0 and time.time() > self.status_timer:
            self.status_message = "Ready"
            self.status_timer = 0
    
    def reset_session(self):
        """Reset session metrics"""
        self.session_start = time.time()
        self.commands_executed = 0
        self.successful_placements = 0
        self.safety_pauses = 0

# Global singleton
state = AppState()

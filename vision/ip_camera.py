# IP Webcam (Phone Camera) Handler
import cv2
import numpy as np
import urllib.request
import threading
from typing import Optional
from ..main.config import IP_CAMERA_URL, CAM_WIDTH, CAM_HEIGHT

class IPCamera:
    """
    Connects to phone camera via IP Webcam app
    
    Setup:
    1. Install "IP Webcam" app on Android
    2. Start server in app
    3. Note the IP address (e.g., http://192.168.1.100:8080)
    4. Set IP_CAMERA_URL in config.py
    """
    
    def __init__(self, url: Optional[str] = None):
        self.url = url or IP_CAMERA_URL
        self.stream_url = f"{self.url}/video"
        self.cap: Optional[cv2.VideoCapture] = None
        self.connected = False
    
    def connect(self) -> bool:
        """Connect to IP camera stream with timeout"""
        result = [False]
        cap_holder = [None]
        
        def _try_connect():
            """Thread worker to attempt connection"""
            try:
                cap = cv2.VideoCapture(self.stream_url)
                if cap.isOpened():
                    cap_holder[0] = cap
                    result[0] = True
            except Exception as e:
                print(f"Connection error: {e}")
        
        # Run connection in thread with timeout
        t = threading.Thread(target=_try_connect, daemon=True)
        t.start()
        t.join(timeout=5.0)  # 5 second max wait
        
        if not result[0]:
            print(f"❌ IP camera timed out: {self.url}")
            return False
        
        self.cap = cap_holder[0]
        
        # Set resolution
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_WIDTH)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_HEIGHT)
        
        self.connected = True
        print(f"✅ Connected to IP camera: {self.url}")
        return True
    
    def read_frame(self) -> Optional[np.ndarray]:
        """
        Read from video stream (low latency, high bandwidth).
        
        NOTE: app.py uses read_snapshot() instead for vision API calls.
        Use this only if you need continuous video feed.
        
        Returns:
            BGR frame or None
        """
        if not self.connected or not self.cap:
            return None
        
        try:
            # Drain buffer to get fresh frame (reduces lag)
            for _ in range(5):
                self.cap.grab()
            
            ret, frame = self.cap.retrieve()
            
            if not ret:
                print("⚠️ Failed to read frame from IP camera")
                return None
            
            return frame
        
        except Exception as e:
            print(f"Frame read error: {e}")
            return None
    
    def disconnect(self):
        """Close camera connection"""
        if self.cap:
            self.cap.release()
            self.connected = False
            print("Disconnected from IP camera")
    
    def get_snapshot_url(self) -> str:
        """Get URL for single snapshot (faster than video stream)"""
        return f"{self.url}/shot.jpg"
    
    def read_snapshot(self) -> Optional[np.ndarray]:
        """
        Read single snapshot (faster, lower latency)
        
        Use this for vision API calls instead of video stream
        """
        try:
            url = self.get_snapshot_url()
            resp = urllib.request.urlopen(url, timeout=2)
            image = np.asarray(bytearray(resp.read()), dtype="uint8")
            frame = cv2.imdecode(image, cv2.IMREAD_COLOR)
            return frame
        
        except Exception as e:
            print(f"Snapshot read error: {e}")
            return None

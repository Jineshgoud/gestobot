# Motion recording and playback - now works with physical arm!
import json
import os
import time
from datetime import datetime
from typing import Optional, List
from ..main.config import RECORDING_DIR, MAX_RECORDINGS, TARGET_FPS

class MotionRecorder:
    """Records and plays back arm movements"""
    
    def __init__(self):
        os.makedirs(RECORDING_DIR, exist_ok=True)
        self.current_recording: List[dict] = []
        self.playback_data: Optional[List[dict]] = None
        self.playback_index = 0
    
    def save_recording(self, frames: List[dict], name: Optional[str] = None) -> str:
        """
        Save recording to JSON file
        
        Args:
            frames: List of arm state dicts
            name: Optional custom name
        
        Returns:
            Saved file path
        """
        if not frames:
            print("No frames to save")
            return None
        
        # Generate filename
        if name is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            name = f"recording_{timestamp}"
        
        filename = f"{name}.json"
        filepath = os.path.join(RECORDING_DIR, filename)
        
        # Recording metadata
        recording = {
            'name': name,
            'timestamp': datetime.now().isoformat(),
            'duration': len(frames) / TARGET_FPS,  # Use config FPS
            'frames': frames
        }
        
        # Save
        with open(filepath, 'w') as f:
            json.dump(recording, f, indent=2)
        
        print(f"✅ Recording saved: {filepath} ({len(frames)} frames)")
        
        # Clean up old recordings if exceeding limit
        self._cleanup_old_recordings()
        
        return filepath
    
    def load_recording(self, name: str) -> bool:
        """Load recording for playback"""
        filepath = os.path.join(RECORDING_DIR, f"{name}.json")
        
        if not os.path.exists(filepath):
            print(f"Recording not found: {filepath}")
            return False
        
        try:
            with open(filepath, 'r') as f:
                recording = json.load(f)
            
            self.playback_data = recording['frames']
            self.playback_index = 0
            
            print(f"✅ Loaded recording: {name} ({len(self.playback_data)} frames)")
            return True
        
        except Exception as e:
            print(f"Failed to load recording: {e}")
            return False
    
    def load_latest(self) -> bool:
        """Load the most recent recording"""
        recordings = self.list_recordings()
        
        if not recordings:
            print("No recordings found")
            return False
        
        # Sort by timestamp (newest first)
        recordings.sort(key=lambda x: x['timestamp'], reverse=True)
        latest = recordings[0]
        
        return self.load_recording(latest['name'])
    
    def get_playback_frame(self) -> Optional[dict]:
        """
        Get next frame during playback
        
        Returns:
            Arm state dict or None if playback finished
        """
        if not self.playback_data or self.playback_index >= len(self.playback_data):
            return None
        
        frame = self.playback_data[self.playback_index]
        self.playback_index += 1
        
        return frame
    
    def reset_playback(self):
        """Reset playback to beginning"""
        self.playback_index = 0
    
    def get_playback_progress(self) -> float:
        """Get playback progress (0.0 to 1.0)"""
        if not self.playback_data:
            return 0.0
        
        return self.playback_index / len(self.playback_data)
    
    def list_recordings(self) -> List[dict]:
        """List all saved recordings (optimized - uses file metadata)"""
        recordings = []
        
        if not os.path.exists(RECORDING_DIR):
            return recordings
        
        # Use file modified time instead of reading JSON (much faster)
        for filename in os.listdir(RECORDING_DIR):
            if not filename.endswith('.json'):
                continue
            
            filepath = os.path.join(RECORDING_DIR, filename)
            
            try:
                stat = os.stat(filepath)
                recordings.append({
                    'name': filename[:-5],  # Remove .json extension
                    'timestamp': datetime.fromtimestamp(stat.st_mtime).isoformat(),
                    'filepath': filepath,
                    'filename': filename
                })
            except:
                continue
        
        return recordings
    
    def _cleanup_old_recordings(self):
        """Delete oldest recordings if exceeding MAX_RECORDINGS"""
        recordings = self.list_recordings()
        
        if len(recordings) <= MAX_RECORDINGS:
            return
        
        # Sort by timestamp (oldest first)
        recordings.sort(key=lambda x: x['timestamp'])
        
        # Delete oldest using actual filenames
        to_delete = len(recordings) - MAX_RECORDINGS
        for i in range(to_delete):
            filepath = recordings[i]['filepath']
            try:
                os.remove(filepath)
                print(f"Deleted old recording: {recordings[i]['name']}")
            except Exception as e:
                print(f"Failed to delete {filepath}: {e}")

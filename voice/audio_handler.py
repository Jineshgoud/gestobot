# Audio recording and TTS playback
try:
    import pyaudio
    _HAS_PYAUDIO = True
except ImportError:
    pyaudio = None
    _HAS_PYAUDIO = False
    print("⚠️ PyAudio not installed — voice recording disabled (pip install pyaudio)")
import wave
import threading
import time
import os
import tempfile
from typing import Optional
from ..main.config import TTS_ENABLED, TTS_SAMPLE_RATE

class AudioHandler:
    """Handles microphone recording and TTS playback"""
    
    def __init__(self):
        # Try to initialize PyAudio (may fail if not installed / no audio device)
        if not _HAS_PYAUDIO:
            self.audio = None
            self.audio_available = False
        else:
            try:
                self.audio = pyaudio.PyAudio()
                self.audio_available = True
            except Exception as e:
                print(f"⚠️ Audio unavailable: {e}")
                self.audio = None
                self.audio_available = False

        self.recording = False
        self.recording_thread: Optional[threading.Thread] = None

        # Recording settings (16kHz for Whisper)
        self.format = pyaudio.paInt16 if _HAS_PYAUDIO else None
        self.channels = 1
        self.rate = 16000  # Whisper prefers 16kHz
        self.chunk = 1024
        
        # TTS settings
        self.tts_rate = TTS_SAMPLE_RATE  # 22050 for TTS output
        
        # Temp file in system temp directory
        self.temp_audio_file = os.path.join(
            tempfile.gettempdir(),
            "gestobot_recording.wav"
        )
    
    def start_recording(self):
        """Start recording from microphone"""
        if not self.audio_available or self.recording:
            return
        
        self.recording = True
        self.recording_thread = threading.Thread(target=self._record_worker, daemon=True)
        self.recording_thread.start()
    
    def stop_recording(self) -> str:
        """Stop recording and return file path"""
        if not self.audio_available:
            return None
        
        self.recording = False
        if self.recording_thread:
            self.recording_thread.join(timeout=5.0)  # Give 5s for long recordings
        
        # Small buffer for file flush
        time.sleep(0.1)
        
        return self.temp_audio_file if os.path.exists(self.temp_audio_file) else None
    
    def _record_worker(self):
        """Background recording worker"""
        if not self.audio_available:
            return
        
        frames = []
        
        try:
            stream = self.audio.open(
                format=self.format,
                channels=self.channels,
                rate=self.rate,
                input=True,
                frames_per_buffer=self.chunk
            )
            
            print("🎤 Recording...")
            
            while self.recording:
                data = stream.read(self.chunk, exception_on_overflow=False)
                frames.append(data)
            
            stream.stop_stream()
            stream.close()
            
            # Save to WAV file
            with wave.open(self.temp_audio_file, 'wb') as wf:
                wf.setnchannels(self.channels)
                wf.setsampwidth(self.audio.get_sample_size(self.format))
                wf.setframerate(self.rate)
                wf.writeframes(b''.join(frames))
            
            print(f"✅ Recording saved: {self.temp_audio_file}")
        
        except Exception as e:
            print(f"Recording error: {e}")
    
    def speak(self, text: str):
        """
        Text-to-speech using Kitten TTS
        
        TODO: Implement Kitten TTS (25MB ONNX model)
        For now, just print
        """
        if not TTS_ENABLED:
            return
        
        print(f"🔊 TTS: {text}")
        
        # TODO: Load Kitten TTS model and synthesize at self.tts_rate (22050 Hz)
        # import onnxruntime
        # session = onnxruntime.InferenceSession(TTS_MODEL_PATH)
        # audio = session.run(...)
        # play audio via pyaudio at self.tts_rate
    
    def cleanup(self):
        """Clean up audio resources"""
        # Stop any active recording first
        if self.recording:
            self.stop_recording()
        
        # Terminate PyAudio
        if self.audio:
            self.audio.terminate()
        
        # Clean up temp file
        if os.path.exists(self.temp_audio_file):
            try:
                os.remove(self.temp_audio_file)
            except:
                pass

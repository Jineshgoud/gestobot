# Groq API Client - Whisper + Llama Scout
import os
import base64
import json
import time
from typing import Optional
from groq import Groq
from ..main.config import (
    GROQ_API_KEY, GROQ_WHISPER_MODEL, GROQ_VISION_MODEL,
    GROQ_MAX_RETRIES, GROQ_TIMEOUT, VISION_CONFIDENCE_THRESHOLD
)

class GroqClient:
    """Handles Groq Whisper (voice) and Llama Scout (vision)"""
    
    def __init__(self):
        api_key = GROQ_API_KEY or os.getenv('GROQ_API_KEY')
        if not api_key:
            print("⚠️ GROQ_API_KEY not set — voice/vision disabled")
            self.client = None
            self.available = False
            return
        
        # Groq SDK manages its own base URL - don't override it
        self.client = Groq(api_key=api_key, timeout=GROQ_TIMEOUT)
        self.available = True
    
    def transcribe_audio(self, audio_file_path: str, retries=0) -> Optional[str]:
        """
        Transcribe audio using Whisper (216× realtime)
        
        Args:
            audio_file_path: Path to audio file (wav, mp3, etc.)
        
        Returns:
            Transcribed text or None
        """
        if not self.available:
            return None
        
        try:
            with open(audio_file_path, 'rb') as audio_file:
                transcription = self.client.audio.transcriptions.create(
                    file=(audio_file_path, audio_file.read()),
                    model=GROQ_WHISPER_MODEL,
                    response_format="text",
                    language="en"
                )
            
            return transcription.strip()
        
        except Exception as e:
            print(f"Whisper transcription error (attempt {retries + 1}/{GROQ_MAX_RETRIES}): {e}")
            
            # Retry on failure
            if retries < GROQ_MAX_RETRIES - 1:
                time.sleep(0.5 * (retries + 1))
                return self.transcribe_audio(audio_file_path, retries + 1)
            
            return None
    
    # NOTE: Not used by app.py — app.py uses AudioHandler.start/stop_recording()
    # Kept for standalone CLI testing only
    def record_and_transcribe(self, duration: float = 4.0) -> Optional[str]:
        """
        Record from microphone and transcribe in real-time
        
        Args:
            duration: Recording duration in seconds
        
        Returns:
            Transcribed text or None
        """
        try:
            import sounddevice as sd
            import soundfile as sf
            import tempfile
            import os
            
            print(f"🎤 Recording for {duration} seconds...")
            
            # Record audio
            sample_rate = 16000  # Whisper prefers 16kHz
            audio = sd.rec(
                int(duration * sample_rate),
                samplerate=sample_rate,
                channels=1,
                dtype='float32'
            )
            sd.wait()
            
            print("✅ Recording complete, transcribing...")
            
            # Save to temporary file
            with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as f:
                temp_path = f.name
                sf.write(temp_path, audio, sample_rate)
            
            # Transcribe
            result = self.transcribe_audio(temp_path)
            
            # Clean up
            try:
                os.remove(temp_path)
            except:
                pass
            
            return result
        
        except ImportError:
            print("❌ sounddevice or soundfile not installed")
            print("Install with: pip install sounddevice soundfile")
            return None
        
        except Exception as e:
            print(f"Recording error: {e}")
            return None
    
    def analyze_frame(self, frame_bgr, retries=0) -> dict:
        """
        Analyze camera frame with Llama 4 Scout (109B multimodal)
        
        One API call returns all three:
        1. Object detection
        2. Placement verification
        3. Safety monitoring
        
        Args:
            frame_bgr: OpenCV BGR frame
        
        Returns:
            {
                'objects': [{'name': 'red block', 'x': 240, 'y': 180}],
                'placed': False,
                'safety': 'clear' or 'human_detected'
            }
        """
        if not self.available:
            return {
                'objects': [],
                'placed': False,
                'safety': 'unavailable'
            }
        
        import cv2
        
        try:
            # Encode frame to base64 JPEG
            _, buffer = cv2.imencode('.jpg', frame_bgr, [cv2.IMWRITE_JPEG_QUALITY, 85])
            base64_image = base64.b64encode(buffer).decode('utf-8')
            
            # Prompt for all three tasks
            prompt = """Analyze this robotic arm workspace image. Provide:

1. OBJECTS: List all objects with colors, pixel coordinates (x, y from top-left)
2. PLACEMENT: Check if any object is correctly placed in a target zone
3. SAFETY: Detect if human hands/body parts are in the workspace

Respond in JSON:
{
  "objects": [{"name": "red block", "x": 240, "y": 180, "confidence": 0.95}],
  "placed": false,
  "safety": "clear" or "human_detected"
}"""
            
            response = self.client.chat.completions.create(
                model=GROQ_VISION_MODEL,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": f"data:image/jpeg;base64,{base64_image}"
                            }
                        }
                    ]
                }],
                temperature=0.3,
                max_tokens=500
                # Note: Llama Scout doesn't support response_format JSON mode
            )
            
            content = response.choices[0].message.content
            
            # Parse JSON (Scout may wrap in markdown)
            if '```json' in content:
                parts = content.split('```json')
                if len(parts) > 1:
                    content = parts[1].split('```')[0].strip()
            elif '```' in content:
                parts = content.split('```')
                if len(parts) >= 3:
                    content = parts[1].strip()
            
            result = json.loads(content)
            
            # Filter low confidence objects
            if 'objects' in result:
                result['objects'] = [
                    obj for obj in result['objects']
                    if obj.get('confidence', 1.0) >= VISION_CONFIDENCE_THRESHOLD
                ]
            
            return result
        
        except Exception as e:
            print(f"Vision analysis error (attempt {retries + 1}/{GROQ_MAX_RETRIES}): {e}")
            
            # Retry on failure
            if retries < GROQ_MAX_RETRIES - 1:
                time.sleep(0.5 * (retries + 1))  # Exponential backoff
                return self.analyze_frame(frame_bgr, retries + 1)
            
            # Final fallback (matches success schema)
            return {
                'objects': [],
                'placed': False,
                'safety': 'unavailable'
            }

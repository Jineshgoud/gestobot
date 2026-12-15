# Kimi K2 Instruct - The Decision Brain
import os
import json
from typing import Optional
from openai import OpenAI
from ..main.config import (
    KIMI_API_KEY, KIMI_BASE_URL, KIMI_MODEL, KIMI_MAX_TOKENS, KIMI_TEMPERATURE,
    SERVO_BASE_MIN, SERVO_BASE_MAX, SERVO_SHOULDER_MIN, SERVO_SHOULDER_MAX,
    SERVO_ELBOW_MIN, SERVO_ELBOW_MAX, SERVO_WRIST_MIN, SERVO_WRIST_MAX,
    SERVO_GRIPPER_MIN, SERVO_GRIPPER_MAX
)

class KimiBrain:
    """
    Kimi K2 Instruct - The AI Brain
    
    Inputs:
    - Voice command (from Whisper)
    - Vision context (from Scout)
    - Current arm state
    
    Outputs:
    - Servo angles JSON
    - Speech response
    """
    
    def __init__(self):
        api_key = KIMI_API_KEY or os.getenv('KIMI_API_KEY')
        if not api_key:
            print("⚠️ KIMI_API_KEY not set — AI decisions disabled")
            self.client = None
            self.available = False
            return
        
        self.client = OpenAI(
            api_key=api_key,
            base_url=KIMI_BASE_URL
        )
        self.available = True
        
        self.system_prompt = f"""You are the brain of a 5-DOF robotic arm controlled by a glove.

SERVO LIMITS:
- base: {SERVO_BASE_MIN}-{SERVO_BASE_MAX}° (rotation)
- shoulder: {SERVO_SHOULDER_MIN}-{SERVO_SHOULDER_MAX}° (up/down)
- elbow: {SERVO_ELBOW_MIN}-{SERVO_ELBOW_MAX}° (bend)
- wrist: {SERVO_WRIST_MIN}-{SERVO_WRIST_MAX}° (tilt)
- gripper: {SERVO_GRIPPER_MIN}° (open) to {SERVO_GRIPPER_MAX}° (closed)

TASK:
1. Interpret voice command
2. Use vision context to locate objects
3. Calculate servo angles to execute command
4. Generate natural speech response

RESPONSE FORMAT (JSON only):
{{
  "base": 90,
  "shoulder": 120,
  "elbow": 60,
  "wrist": 45,
  "gripper": 10,
  "speech": "Moving to the red block",
  "reasoning": "Red block is at left, rotating base to 45°"
}}

RULES:
- Always stay within servo limits
- If vision shows safety alert, set all angles to current position and speech to warning
- If object not found, say so in speech
- Be concise in speech (max 10 words)
"""
        
        self.conversation_history = []
    
    def decide(self, voice_command: str, vision_context: dict, 
               current_arm: dict) -> Optional[dict]:
        """
        Main decision function
        
        Args:
            voice_command: "Pick up the red block"
            vision_context: {objects: [...], placed: False, safety: "clear"}
            current_arm: {base: 90, shoulder: 90, ...}
        
        Returns:
            {
                'base': 90,
                'shoulder': 120,
                'elbow': 60,
                'wrist': 45,
                'gripper': 10,
                'speech': 'Moving to red block',
                'reasoning': '...'
            }
        """
        if not self.available:
            return None
        
        try:
            # SAFETY ENFORCEMENT - Override AI if human detected
            if vision_context.get('safety') == 'human_detected':
                return {
                    'base':     current_arm.get('base', 90),
                    'shoulder': current_arm.get('shoulder', 90),
                    'elbow':    current_arm.get('elbow', 90),
                    'wrist':    current_arm.get('wrist', 90),
                    'gripper':  current_arm.get('gripper', SERVO_GRIPPER_MIN),
                    'speech':   'Human detected. Arm paused.',
                    'reasoning': 'Safety override - human in workspace'
                }
            # Build context message
            context = f"""VOICE COMMAND: "{voice_command}"

VISION CONTEXT:
- Objects detected: {json.dumps(vision_context.get('objects', []))}
- Placement status: {'Placed' if vision_context.get('placed', False) else 'Not placed'}
- Safety status: {vision_context.get('safety', 'unavailable')}

CURRENT ARM STATE:
{json.dumps(current_arm, indent=2)}

Decide the next servo angles and what to say."""
            
            # Add to conversation history
            self.conversation_history.append({
                "role": "user",
                "content": context
            })
            
            # Keep only last 10 messages (context window management)
            if len(self.conversation_history) > 10:
                self.conversation_history = self.conversation_history[-10:]
                
                # Always ensure history starts with user role
                while (self.conversation_history and 
                       self.conversation_history[0]['role'] != 'user'):
                    self.conversation_history.pop(0)
            
            # Call Kimi K2
            response = self.client.chat.completions.create(
                model=KIMI_MODEL,
                messages=[
                    {"role": "system", "content": self.system_prompt},
                    *self.conversation_history
                ],
                temperature=KIMI_TEMPERATURE,
                max_tokens=KIMI_MAX_TOKENS
                # Note: OpenRouter free tier doesn't support response_format
            )
            
            content = response.choices[0].message.content
            
            # Add assistant response to history
            self.conversation_history.append({
                "role": "assistant",
                "content": content
            })
            
            # Parse JSON (strip markdown if response_format fails silently)
            if '```' in content:
                parts = content.split('```')
                if len(parts) >= 3:
                    content = parts[1]
                    if content.startswith('json'):
                        content = content[4:].strip()
            
            decision = json.loads(content)
            
            # Validate servo limits
            decision['base'] = self._clamp(decision.get('base', 90), 
                                          SERVO_BASE_MIN, SERVO_BASE_MAX)
            decision['shoulder'] = self._clamp(decision.get('shoulder', 90),
                                              SERVO_SHOULDER_MIN, SERVO_SHOULDER_MAX)
            decision['elbow'] = self._clamp(decision.get('elbow', 90),
                                           SERVO_ELBOW_MIN, SERVO_ELBOW_MAX)
            decision['wrist'] = self._clamp(decision.get('wrist', 90),
                                           SERVO_WRIST_MIN, SERVO_WRIST_MAX)
            decision['gripper'] = self._clamp(decision.get('gripper', 10),
                                             SERVO_GRIPPER_MIN, SERVO_GRIPPER_MAX)
            
            return decision
        
        except Exception as e:
            print(f"Kimi decision error: {e}")
            return None
    
    def _clamp(self, value: float, min_val: float, max_val: float) -> int:
        """Clamp value to range and return integer for servo angles"""
        return int(max(min_val, min(max_val, value)))
    
    def reset_conversation(self):
        """Clear conversation history"""
        self.conversation_history = []

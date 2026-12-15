# Main application - Hardware + AI Stack
import pygame
import cv2
import time
import threading
from queue import Empty

from .config import *
from .state_manager import state, ArmState
from ..hardware import ArduinoSerialBridge
from ..ai import GroqClient, KimiBrain
from ..voice import AudioHandler
from ..vision import IPCamera
from ..robotic_arm import RoboticArm
from ..robotic_arm.arm_renderer import ArmRenderer
from ..record_playback import MotionRecorder

def main():
    """Main application loop"""
    
    # === INITIALIZATION ===
    pygame.init()
    screen = pygame.display.set_mode((SCREEN_WIDTH, SCREEN_HEIGHT))
    pygame.display.set_caption("GestoBot - Hardware + AI Stack")
    clock = pygame.time.Clock()
    
    # Fonts
    font = pygame.font.Font(None, 24)
    font_large = pygame.font.Font(None, 36)
    font_small = pygame.font.Font(None, 18)
    
    # Camera (IP Webcam or local)
    cap = None  # Initialize to None
    if USE_IP_CAMERA:
        camera = IPCamera()
        if not camera.connect():
            print("⚠️ IP camera failed, falling back to local webcam")
            cap = cv2.VideoCapture(CAM_INDEX)
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_WIDTH)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_HEIGHT)
            camera = None
    else:
        camera = None
        cap = cv2.VideoCapture(CAM_INDEX)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_HEIGHT)
    
    # Hardware (Arduino Serial Bridge)
    arduino = None
    if not SIMULATION_MODE:
        arduino = ArduinoSerialBridge()
        if arduino.connect():
            arduino.calibrate()
        else:
            print("⚠️ Failed to connect to Arduino - switching to SIMULATION_MODE")
            state.simulation_mode = True
    
    # AI
    groq = GroqClient()
    kimi = KimiBrain()
    audio = AudioHandler()
    
    # Virtual arm (always created for simulation mode)
    arm = RoboticArm()
    renderer = ArmRenderer()
    
    # Motion recorder (persistent across session)
    recorder = MotionRecorder()
    
    # Timing
    last_vision_time = 0
    last_ai_decision_time = 0
    fps_samples = []
    
    # Voice recording state
    voice_recording = False
    
    # Thread-safe camera lock
    camera_lock = threading.Lock()
    
    # === BACKGROUND THREADS ===
    
    def vision_worker():
        """Background thread for vision processing - every 2 seconds"""
        nonlocal last_vision_time
        
        while state.running:
            if time.time() - last_vision_time < VISION_INTERVAL:
                time.sleep(0.1)
                continue
            
            # Get frame from IP camera or local webcam
            frame = None
            if camera:
                frame = camera.read_snapshot()  # Faster than video stream
            elif cap:
                with camera_lock:  # Thread-safe camera access
                    ret, frame = cap.read()
                    frame = frame if ret else None
            
            if frame is None:
                time.sleep(0.1)
                continue
            
            # Cache frame for display (avoid double read)
            state.latest_frame = frame
            
            # Call Llama Scout
            vision_result = groq.analyze_frame(frame)
            
            # Update state
            state.vision.objects_detected = vision_result.get('objects', [])
            state.vision.placement_status = "placed" if vision_result.get('placed', False) else "not_placed"
            state.vision.safety_alert = vision_result.get('safety', 'unavailable')
            state.vision.last_update = time.time()
            
            # Safety check
            if state.vision.safety_alert == 'human_detected':
                if SAFETY_PAUSE_ON_HUMAN:
                    state.paused = True
                    state.safety_pauses += 1
                    state.set_status("⚠️ SAFETY PAUSE - Human detected", 5.0)
            
            last_vision_time = time.time()
    
    def ai_decision_worker():
        """Background thread for AI decisions"""
        while state.running:
            try:
                # Check for voice commands
                voice_cmd = state.voice_queue.get(timeout=0.5)
                
                # Get latest vision context
                vision_ctx = {
                    'objects': state.vision.objects_detected,
                    'placed': state.vision.placement_status == "placed",
                    'safety': state.vision.safety_alert
                }
                
                # Get current arm state
                current_arm = state.arm.to_dict()
                
                # Ask Kimi to decide
                decision = kimi.decide(voice_cmd, vision_ctx, current_arm)
                
                if decision:
                    # Put decision in response queue
                    state.ai_response_queue.put(decision)
                    state.commands_executed += 1
            
            except Empty:
                continue
            except Exception as e:
                print(f"AI decision error: {e}")
    
    # Start background threads
    vision_thread = threading.Thread(target=vision_worker, daemon=True)
    ai_thread = threading.Thread(target=ai_decision_worker, daemon=True)
    
    vision_thread.start()
    ai_thread.start()
    
    print("✅ GestoBot initialized")
    print(f"Mode: {'SIMULATION' if state.simulation_mode else 'HARDWARE'}")
    print("\nControls:")
    print("  SPACE - Start/Stop voice recording")
    print("  R - Start/Stop motion recording")
    print("  P - Playback last recording")
    print("  M - Toggle simulation/hardware mode")
    print("  ESC - Quit")
    
    if state.simulation_mode:
        print("\nSimulation Keyboard Controls:")
        print("  W/S - Shoulder up/down")
        print("  A/D - Base left/right")
        print("  Q/E - Elbow down/up")
        print("  G - Toggle gripper")
    
    state.reset_session()
    kimi.reset_conversation()  # Clear AI conversation history
    
    # === MAIN LOOP ===
    while state.running:
        frame_start = time.time()
        
        # === EVENT HANDLING ===
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                state.running = False
            
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    state.running = False
                
                elif event.key == pygame.K_SPACE:
                    # Toggle voice recording
                    if not voice_recording:
                        audio.start_recording()
                        voice_recording = True
                        state.set_status("🎤 Recording voice...", 999)
                    else:
                        audio_file = audio.stop_recording()
                        voice_recording = False
                        state.set_status("Processing voice...", 2.0)
                        
                        # Transcribe in background
                        def transcribe():
                            text = groq.transcribe_audio(audio_file)
                            if text:
                                print(f"Voice: {text}")
                                state.voice_queue.put(text)
                                state.set_status(f"Command: {text}", 3.0)
                        
                        threading.Thread(target=transcribe, daemon=True).start()
                
                elif event.key == pygame.K_r:
                    # Toggle recording
                    state.is_recording = not state.is_recording
                    if state.is_recording:
                        state.current_recording = []
                        state.set_status("🔴 Recording motion", 999)
                    else:
                        # Save recording
                        recorder.save_recording(state.current_recording)
                        state.set_status(f"✅ Saved {len(state.current_recording)} frames", 3.0)
                
                elif event.key == pygame.K_p:
                    # Toggle playback
                    if not state.is_playing_back:
                        # Load latest recording
                        if recorder.load_latest():
                            state.is_playing_back = True
                            state.set_status("▶️ Playing back", 999)
                        else:
                            state.set_status("❌ No recordings found", 3.0)
                    else:
                        # Stop playback
                        state.is_playing_back = False
                        recorder.reset_playback()
                        state.set_status("⏹️ Stopped", 2.0)
                
                elif event.key == pygame.K_m:
                    # Toggle mode
                    state.simulation_mode = not state.simulation_mode
                    state.set_status(f"Mode: {'SIMULATION' if state.simulation_mode else 'HARDWARE'}", 3.0)
                
                # Simulation keyboard controls (WASDQEG)
                elif state.simulation_mode:
                    if event.key == pygame.K_w:
                        # Shoulder up
                        state.target_arm.shoulder = min(SERVO_SHOULDER_MAX, state.target_arm.shoulder + 5)
                    elif event.key == pygame.K_s:
                        # Shoulder down
                        state.target_arm.shoulder = max(SERVO_SHOULDER_MIN, state.target_arm.shoulder - 5)
                    elif event.key == pygame.K_a:
                        # Base left
                        state.target_arm.base = max(SERVO_BASE_MIN, state.target_arm.base - 5)
                    elif event.key == pygame.K_d:
                        # Base right
                        state.target_arm.base = min(SERVO_BASE_MAX, state.target_arm.base + 5)
                    elif event.key == pygame.K_q:
                        # Elbow down
                        state.target_arm.elbow = max(SERVO_ELBOW_MIN, state.target_arm.elbow - 5)
                    elif event.key == pygame.K_e:
                        # Elbow up
                        state.target_arm.elbow = min(SERVO_ELBOW_MAX, state.target_arm.elbow + 5)
                    elif event.key == pygame.K_g:
                        # Toggle gripper
                        state.target_arm.gripper = SERVO_GRIPPER_MAX \
                            if state.target_arm.gripper < 40 else SERVO_GRIPPER_MIN
        
        # === READ MPU6050 (if hardware mode) ===
        if not state.simulation_mode and arduino and arduino.connected:
            mpu_data = arduino.update()
            
            # Map MPU angles to arm joints
            # Base = yaw, Shoulder = pitch, Elbow = roll, Wrist = wrist sensor
            state.target_arm.base = 90 + mpu_data['yaw']
            state.target_arm.shoulder = 90 + mpu_data['pitch']
            state.target_arm.elbow = 90 + mpu_data['roll']
            state.target_arm.wrist = 90 + mpu_data['wrist']
            
            # Touch sensor for gripper
            if mpu_data['touch']:
                state.target_arm.gripper = SERVO_GRIPPER_MAX  # Close
            else:
                state.target_arm.gripper = SERVO_GRIPPER_MIN  # Open
        
        # === PROCESS AI DECISIONS ===
        try:
            decision = state.ai_response_queue.get_nowait()
            
            # Update target arm state
            state.target_arm.base = decision['base']
            state.target_arm.shoulder = decision['shoulder']
            state.target_arm.elbow = decision['elbow']
            state.target_arm.wrist = decision['wrist']
            state.target_arm.gripper = decision['gripper']
            
            # Speak response (non-blocking)
            speech = decision.get('speech', '')
            if speech:
                state.last_speech = speech
                threading.Thread(
                    target=audio.speak,
                    args=(speech,),
                    daemon=True
                ).start()
            
            if SHOW_AI_RESPONSES:
                print(f"Kimi: {decision}")
        
        except Empty:
            pass
        
        # === SMOOTH INTERPOLATION ===
        # Gradually move current arm towards target arm
        alpha = 0.15
        state.arm.base += (state.target_arm.base - state.arm.base) * alpha
        state.arm.shoulder += (state.target_arm.shoulder - state.arm.shoulder) * alpha
        state.arm.elbow += (state.target_arm.elbow - state.arm.elbow) * alpha
        state.arm.wrist += (state.target_arm.wrist - state.arm.wrist) * alpha
        state.arm.gripper += (state.target_arm.gripper - state.arm.gripper) * alpha
        
        # === PLAYBACK ===
        if state.is_playing_back:
            frame = recorder.get_playback_frame()
            if frame:
                # Set target from playback frame
                state.target_arm.base = frame.get('base', 90)
                state.target_arm.shoulder = frame.get('shoulder', 90)
                state.target_arm.elbow = frame.get('elbow', 90)
                state.target_arm.wrist = frame.get('wrist', 90)
                state.target_arm.gripper = frame.get('gripper', 10)
            else:
                # Playback finished
                state.is_playing_back = False
                recorder.reset_playback()
                state.set_status("✅ Playback complete", 3.0)
        
        # === SEND TO ARDUINO (if hardware mode) ===
        if not state.simulation_mode and arduino and arduino.connected:
            arduino.send_command(
                int(state.arm.base),
                int(state.arm.shoulder),
                int(state.arm.elbow),
                int(state.arm.wrist),
                int(state.arm.gripper)
            )
        
        # === UPDATE VIRTUAL ARM ===
        arm.set_angles(
            state.arm.base,
            state.arm.shoulder,
            state.arm.elbow,
            state.arm.wrist,
            state.arm.gripper
        )
        arm.update()
        
        # === RECORD FRAME ===
        if state.is_recording:
            state.current_recording.append(state.arm.to_dict())
        
        # === RENDERING ===
        screen.fill(BG_COLOR)
        
        # Draw virtual arm
        renderer.draw(screen, arm)
        
        # Draw webcam feed (IP camera or local) - use cached frame
        if SHOW_WEBCAM:
            frame = state.latest_frame  # Use cached frame from vision_worker
            
            # Fallback: read directly if no cached frame yet
            if frame is None:
                if camera:
                    frame = camera.read_snapshot()
                elif cap:
                    with camera_lock:
                        ret, frame = cap.read()
                        frame = frame if ret else None
            
            if frame is not None:
                frame = cv2.flip(frame, 1)
                frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                frame_surface = pygame.surfarray.make_surface(frame_rgb.swapaxes(0, 1))
                frame_surface = pygame.transform.scale(frame_surface, (320, 240))
                screen.blit(frame_surface, (SCREEN_WIDTH - 330, 10))
        
        # === HUD ===
        y_offset = 10
        
        # FPS
        fps = clock.get_fps()
        fps_text = font.render(f"FPS: {fps:.1f}", True, (100, 255, 100))
        screen.blit(fps_text, (10, y_offset))
        y_offset += 30
        
        # Mode
        mode_text = font.render(f"Mode: {'SIMULATION' if state.simulation_mode else 'HARDWARE'}", 
                               True, (255, 200, 100))
        screen.blit(mode_text, (10, y_offset))
        y_offset += 30
        
        # Arm angles
        angles_text = font_small.render(
            f"Base:{state.arm.base:.0f}° Shoulder:{state.arm.shoulder:.0f}° "
            f"Elbow:{state.arm.elbow:.0f}° Wrist:{state.arm.wrist:.0f}° Gripper:{state.arm.gripper:.0f}°",
            True, (200, 200, 200)
        )
        screen.blit(angles_text, (10, y_offset))
        y_offset += 25
        
        # Vision status
        if not state.vision.is_stale():
            vision_text = font_small.render(
                f"Objects: {len(state.vision.objects_detected)} | {state.vision.safety_alert}",
                True, (150, 200, 255)
            )
            screen.blit(vision_text, (10, y_offset))
        y_offset += 25
        
        # Last speech
        if state.last_speech:
            speech_text = font.render(f"🔊 {state.last_speech}", True, (255, 255, 150))
            screen.blit(speech_text, (10, y_offset))
        y_offset += 30
        
        # Status message
        state.update_status()
        status_text = font_large.render(state.status_message, True, (255, 255, 255))
        screen.blit(status_text, (10, SCREEN_HEIGHT - 50))
        
        # Recording indicator
        if state.is_recording:
            rec_text = font_large.render("🔴 REC", True, (255, 50, 50))
            screen.blit(rec_text, (SCREEN_WIDTH - 120, SCREEN_HEIGHT - 50))
        
        # Playback indicator
        if state.is_playing_back:
            play_text = font_large.render("▶️ PLAY", True, (100, 255, 100))
            screen.blit(play_text, (SCREEN_WIDTH - 150, SCREEN_HEIGHT - 50))
        
        pygame.display.flip()
        clock.tick(TARGET_FPS)
        
        # Track FPS
        frame_time = time.time() - frame_start
        fps_samples.append(1.0 / frame_time if frame_time > 0 else 60)
        if len(fps_samples) > 30:
            fps_samples.pop(0)
    
    # === CLEANUP ===
    print("\nShutting down...")
    
    if arduino:
        arduino.disconnect()
    
    if camera:
        camera.disconnect()
    
    audio.cleanup()
    
    if 'cap' in locals() and cap:
        cap.release()
    
    pygame.quit()
    
    # Print session stats
    session_time = time.time() - state.session_start
    avg_fps = sum(fps_samples) / len(fps_samples) if fps_samples else 0
    
    print(f"\nSession Stats:")
    print(f"  Duration: {session_time:.1f}s")
    print(f"  Commands: {state.commands_executed}")
    print(f"  Placements: {state.successful_placements}")
    print(f"  Safety pauses: {state.safety_pauses}")
    print(f"  Avg FPS: {avg_fps:.1f}")

if __name__ == "__main__":
    main()

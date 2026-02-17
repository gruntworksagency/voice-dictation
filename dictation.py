#!/usr/bin/env python3
"""
Local Low-Latency Voice Dictation Tool
With simple status window
"""

import sys
import time
import threading
import numpy as np
import pyaudio
import whisper
import keyboard
import pyautogui
import pyperclip
import warnings

try:
    import tkinter as tk
    HAS_TKINTER = True
except ImportError:
    HAS_TKINTER = False

pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.01
warnings.filterwarnings("ignore")

CHUNK = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000

def log(msg):
    print(msg)
    sys.stdout.flush()

class SimpleUI:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("Voice Dictation")
        self.root.geometry("400x220")
        self.root.attributes("-topmost", True)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        
        self.status_label = tk.Label(self.root, text="Status: Ready", font=("Arial", 12, "bold"), fg="green")
        self.status_label.pack(pady=10)
        
        tk.Label(self.root, text="Last transcription:").pack()
        
        self.text_box = tk.Text(self.root, height=5, wrap="word")
        self.text_box.pack(fill="both", expand=True, padx=10)
        
        btn_frame = tk.Frame(self.root)
        btn_frame.pack(pady=10)
        
        tk.Button(btn_frame, text="Copy to Clipboard", command=self.copy_text).pack()
        
        self.pending_status = None
        self.pending_text = None
        self.last_text = ""
        self.is_recording = False
        self.running = True
        
        self.root.update()
    
    def set_status(self, text, color="black"):
        self.pending_status = (text, color)
    
    def set_last_text(self, text):
        self.pending_text = text
    
    def update(self):
        if self.pending_status:
            text, color = self.pending_status
            self.status_label.config(text=f"Status: {text}", fg=color)
            self.is_recording = (text == "Recording...")
            self.pending_status = None
        
        if self.pending_text:
            self.last_text = self.pending_text
            self.text_box.delete("1.0", "end")
            self.text_box.insert("1.0", self.pending_text)
            self.pending_text = None
        
        try:
            self.root.update()
        except:
            pass
    
    def copy_text(self):
        if self.last_text:
            pyperclip.copy(self.last_text)
            self.set_status("Copied!", "green")
            time.sleep(1)
            status = "Recording" if self.is_recording else "Ready"
            color = "red" if self.is_recording else "green"
            self.set_status(status, color)
    
    def on_close(self):
        self.running = False
        self.root.destroy()

class VoiceDictation:
    def __init__(self, use_ui=True):
        self.use_ui = use_ui and HAS_TKINTER
        
        if self.use_ui:
            self.ui = SimpleUI()
            self.ui.set_status("Loading model...", "orange")
        
        log("Loading Whisper model (tiny.en)...")
        
        self.model = whisper.load_model("tiny.en")
        
        if self.use_ui:
            self.ui.set_status("Ready", "green")
        
        log("Ready! Press Ctrl+Win to start/stop recording.")
        
        self.audio = pyaudio.PyAudio()
        self.stream = None
        self.frames = []
        self.is_recording = False
        self.hotkey = "ctrl+windows"
        self.running = True
        
        self.trigger_toggle = False
        self.processing_toggle = False
        
        # Thread safety lock for shared state
        self.lock = threading.Lock()
    
    def toggle_recording(self):
        self.trigger_toggle = True
    
    def process_toggle(self):
        if self.processing_toggle:
            log("Ignoring hotkey - still processing previous toggle")
            return
        
        self.processing_toggle = True
        
        with self.lock:
            is_recording = self.is_recording
        
        log(f"Hotkey pressed! is_recording={is_recording}")
        
        if not is_recording:
            with self.lock:
                self.is_recording = True
                self.frames = []
            
            if self.use_ui:
                self.ui.set_status("Recording...", "red")
            
            log("Recording started...")
            
            try:
                self.stream = self.audio.open(
                    format=FORMAT,
                    channels=CHANNELS,
                    rate=RATE,
                    input=True,
                    frames_per_buffer=CHUNK
                )
                
                self.recording_thread = threading.Thread(target=self._record_audio)
                self.recording_thread.daemon = True
                self.recording_thread.start()
            except Exception as e:
                log(f"Failed to start recording: {e}")
                with self.lock:
                    self.is_recording = False
                if self.use_ui:
                    self.ui.set_status("Recording failed", "red")
        else:
            log("STOPPING RECORDING - BEGIN")
            
            # Step 1: Signal recording to stop
            with self.lock:
                self.is_recording = False
            
            if self.use_ui:
                self.ui.set_status("Processing...", "orange")
            
            log("Recording stopped, processing...")
            
            # Step 2: Wait for recording thread to see the stop signal
            time.sleep(0.05)  # Give thread time to check is_recording
            
            # Step 3: Close the stream (this will unblock any pending reads by raising an error)
            if self.stream:
                log("Closing audio stream (will interrupt recording thread)...")
                local_stream = self.stream
                self.stream = None  # Clear the reference so recording thread sees it
                try:
                    if local_stream.is_active():
                        local_stream.stop_stream()
                    local_stream.close()
                    log("Audio stream closed")
                except Exception as e:
                    log(f"Error closing stream: {e}")
            
            # Step 4: Wait for recording thread to finish (it should exit quickly now)
            if hasattr(self, 'recording_thread') and self.recording_thread.is_alive():
                log("Waiting for recording thread to finish...")
                self.recording_thread.join(timeout=1.0)
                if self.recording_thread.is_alive():
                    log("WARNING: Recording thread still alive after 1 second")
            
            # Get frames copy under lock and clear them
            log("Getting audio frames...")
            try:
                with self.lock:
                    frames_copy = list(self.frames)
                    frame_count = len(self.frames)
                    # Clear frames to prevent memory buildup
                    self.frames = []
            except Exception as e:
                log(f"Error getting frames: {e}")
                frames_copy = []
                frame_count = 0
            
            log(f"Got {frame_count} frames")
            
            if not frames_copy:
                log("No audio data recorded")
                if self.use_ui:
                    self.ui.set_status("Ready", "green")
            else:
                log("Processing audio...")
                try:
                    log("Converting frames to audio data...")
                    combined_frames = b''.join(frames_copy)
                    log(f"Combined frames size: {len(combined_frames)} bytes")
                    
                    if len(combined_frames) == 0:
                        log("Empty combined frames")
                        if self.use_ui:
                            self.ui.set_status("Ready", "green")
                    else:
                        audio_data = np.frombuffer(combined_frames, dtype=np.int16)
                        log(f"Audio data shape: {audio_data.shape}")
                        
                        if len(audio_data) == 0:
                            log("Empty audio data")
                            if self.use_ui:
                                self.ui.set_status("Ready", "green")
                        else:
                            log("Normalizing audio...")
                            audio_float = audio_data.astype(np.float32) / 32768.0
                            
                            log("Starting transcription...")
                            result = self.model.transcribe(audio_float, language="en")
                            text = result["text"].strip()
                            log(f"Transcription complete: '{text}'")
                            
                            if text:
                                log(f"Transcribed: \"{text}\"")
                                
                                if self.use_ui:
                                    self.ui.set_last_text(text)
                                    self.ui.set_status("Ready", "green")
                                
                                # Copy to clipboard separately
                                try:
                                    log("Copying to clipboard...")
                                    pyperclip.copy(text)
                                    log("Clipboard copy successful")
                                except Exception as e:
                                    log(f"Error copying to clipboard: {e}")
                                
                                # Type text separately
                                try:
                                    log("Typing text...")
                                    time.sleep(0.1)
                                    keyboard.write(text)
                                    log("Text typed successfully\n")
                                except Exception as e:
                                    log(f"Error typing text: {e}")
                                    import traceback
                                    traceback.print_exc()
                            else:
                                if self.use_ui:
                                    self.ui.set_status("Ready", "green")
                                log("No speech detected\n")
                        
                except Exception as e:
                    error_msg = f"Error during processing: {e}"
                    log(error_msg)
                    import traceback
                    traceback.print_exc()
                    if self.use_ui:
                        self.ui.set_status(error_msg[:50], "red")
            
            log("STOPPING RECORDING - END")
            
        self.trigger_toggle = False
        self.processing_toggle = False
    
    def _record_audio(self):
        """Record audio in a separate thread"""
        log("Recording thread started")
        
        while self.running:
            # Check if we should stop
            with self.lock:
                should_record = self.is_recording
                current_stream = self.stream
            
            if not should_record:
                log("Recording thread: stopping (is_recording=False)")
                break
            
            if current_stream is None:
                log("Recording thread: stream is None, exiting")
                break
            
            try:
                # Read audio data - this blocks until data is available
                # If stream is closed, this will raise an exception
                data = current_stream.read(CHUNK, exception_on_overflow=False)
                
                # Double-check we're still recording before appending
                with self.lock:
                    if self.is_recording:
                        self.frames.append(data)
                        
            except OSError as e:
                # Stream was closed or error occurred
                log(f"Recording thread: stream error (stream likely closed): {e}")
                break
            except Exception as e:
                log(f"Recording error: {e}")
                import traceback
                traceback.print_exc()
                break
        
        log("Recording thread ended")
    
    def run(self):
        log(f"Registering hotkey: {self.hotkey}")
        try:
            keyboard.add_hotkey(self.hotkey, self.toggle_recording)
            log("Hotkey registered. Waiting for input...")
        except Exception as e:
            log(f"Failed to register hotkey: {e}")
            return
        
        try:
            while self.running:
                try:
                    if self.trigger_toggle:
                        self.process_toggle()
                    
                    if self.use_ui:
                        try:
                            self.ui.update()
                        except Exception as e:
                            log(f"UI update error: {e}")
                    else:
                        time.sleep(0.01)
                except Exception as e:
                    log(f"Error in main loop: {e}")
                    import traceback
                    traceback.print_exc()
                    time.sleep(0.1)
        except KeyboardInterrupt:
            log("Keyboard interrupt received")
        finally:
            self.shutdown()
    
    def shutdown(self):
        self.running = False
        log("Shutting down...")
        
        try:
            with self.lock:
                is_recording = self.is_recording
            
            if is_recording and self.stream:
                try:
                    self.stream.stop_stream()
                    self.stream.close()
                except Exception as e:
                    log(f"Error stopping stream: {e}")
            
            # Wait for recording thread to finish
            if hasattr(self, 'recording_thread') and self.recording_thread.is_alive():
                self.recording_thread.join(timeout=2.0)
            
            self.audio.terminate()
            
            if self.use_ui:
                try:
                    self.ui.on_close()
                except Exception as e:
                    log(f"Error closing UI: {e}")
        except Exception as e:
            log(f"Error during shutdown: {e}")
        
        sys.exit(0)

if __name__ == "__main__":
    try:
        use_ui = HAS_TKINTER
        app = VoiceDictation(use_ui=use_ui)
        app.run()
    except Exception as e:
        log(f"Fatal error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

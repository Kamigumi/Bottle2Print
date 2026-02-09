import tkinter as tk
import serial
import serial.tools.list_ports
import threading
import time
import os
from PyPDF2 import PdfReader
import win32print
import subprocess
import pyautogui
import win32gui
from PIL import Image, ImageTk
import sys




# =========================
# PYINSTALLER HELPER
# =========================
def resource_path(relative_path):
    """Get absolute path to resource, works for dev and PyInstaller bundle"""
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, relative_path)




# =========================
# SUMATRAPDF CONFIG
# =========================
SUMATRA_EXE = "SumatraPDF-3.5.2-64.exe"
SUMATRA_PATH = resource_path(SUMATRA_EXE)


# =========================
# BRAND COLORS (from logo)
# =========================
COLOR_BG = "#F0F4F0"              # Light green-tinted background
COLOR_PRIMARY = "#4CAF50"         # Green (main brand)
COLOR_PRIMARY_DARK = "#2E7D32"    # Dark green (headers/accents)
COLOR_ACCENT = "#2979FF"          # Blue (bottle cap accent)
COLOR_WHITE = "#FFFFFF"
COLOR_TEXT = "#1B5E20"            # Dark green for text
COLOR_TEXT_LIGHT = "#666666"      # Muted text
COLOR_ERROR = "#D32F2F"           # Red for errors
COLOR_WARNING = "#F57C00"         # Orange for warnings
COLOR_SUCCESS = "#2E7D32"         # Dark green for success
COLOR_CARD = "#FFFFFF"            # Card/panel background
COLOR_DISABLED_BG = "#BDBDBD"     # Disabled button background




bluetooth_session_active = False


hardware_connected = False
# Printer names - will be auto-detected at startup
COLOR_PRINTER = None
BW_PRINTER = None


SUPPORTS_COLOR_CONTROL = False
# =========================
# VALIDATION CONFIG
# =========================
MAX_FILE_SIZE_MB = 10
INACTIVITY_TIMEOUT_MS = 60000       # 60 seconds before "Are you still there?" prompt
PROMPT_RESPONSE_TIMEOUT_MS = 60000  # 60 seconds to respond before auto-reset
MAX_PROMPT_COUNT = 5                # Max YES responses before forced reset




# =========================
# BLUETOOTH CONFIG
# =========================
# fsquirt.exe saves to Documents on fresh Windows installs (not Documents\Bluetooth)
BLUETOOTH_FOLDER = os.path.join(os.path.expanduser("~"), "Documents")




# =========================
# CONFIGURATION
# =========================
BAUD_RATE = 9600
MAX_PAGES = 5




# =========================
# GLOBAL STATE
# =========================
printing_enabled = False
selected_pdf = None
color_mode = "BW"
ser = None
bottle_count = 0  # Track bottle count from Arduino
fsquirt_process = None  # Track fsquirt process for efficient polling
print_in_progress = False  # True while printer is physically printing
print_job_started = False  # Guard against rapid BW/COLOR button presses
auto_confirm_thread = None  # Track auto-confirm thread to prevent duplicates


# Inactivity prompt state
prompt_count = 0
prompt_active = False
inactivity_timer_id = None
prompt_timeout_id = None


# Page limit prompt state (waiting for Arduino YES/NO)
page_limit_pending = False
pending_pdf_path = None
pending_pdf_filename = None




# =========================
# SERIAL PORT AUTO-DETECTION
# =========================
def find_arduino_port():
    """Auto-detect Arduino COM port by scanning available serial ports"""
    ports = serial.tools.list_ports.comports()


    # First pass: look for Arduino by known USB vendor/product IDs
    for port in ports:
        desc = (port.description or "").lower()
        mfr = (port.manufacturer or "").lower()
        # Common Arduino identifiers
        if any(keyword in desc for keyword in ["arduino", "ch340", "cp210", "ftdi", "usb-serial", "usb serial"]):
            print(f"[ARDUINO] 🔍 Found Arduino by description: {port.device} ({port.description})")
            return port.device
        if any(keyword in mfr for keyword in ["arduino", "wch", "silicon labs", "ftdi"]):
            print(f"[ARDUINO] 🔍 Found Arduino by manufacturer: {port.device} ({port.manufacturer})")
            return port.device


    # Second pass: try any available COM port
    for port in ports:
        print(f"[ARDUINO] 🔍 Trying fallback port: {port.device} ({port.description})")
        return port.device


    print("[ARDUINO] ❌ No COM ports found")
    return None




# =========================
# SERIAL LISTENER
# =========================
def serial_listener():
    global printing_enabled, hardware_connected, ser, bottle_count


    while True:
        try:
            port = find_arduino_port()
            if port is None:
                root.after(0, lambda: status_label.config(
                    text="⚠️ Arduino not found!\nPlease connect the Arduino via USB",
                    fg=COLOR_ERROR
                ))
                time.sleep(5)
                continue


            print(f"[ARDUINO] 🔌 Connecting to {port}...")
            ser = serial.Serial(port, BAUD_RATE, timeout=1)
            time.sleep(2)


            hardware_connected = True
            root.after(0, lambda: status_label.config(
                text="Insert plastic bottles to enable printing",
                fg=COLOR_TEXT
            ))
            print("[ARDUINO] ✅ Connected")


            while True:
                line = ser.readline().decode(errors="ignore").strip()
               
                # ✅ Log all Arduino messages to console
                if line:
                    print(f"[ARDUINO] {line}")


                # ✅ Update bottle count from Arduino
                if "Current Bottle Count:" in line or "Updated Bottle Count:" in line:
                    try:
                        count = int(line.split(":")[-1].strip())
                        bottle_count = count
                        root.after(0, lambda c=count: (
                            bottle_counter_label.config(text=f"Bottles: {c}/5"),
                            update_bottle_progress(c)
                        ))
                        print(f"[PYTHON] 📊 Bottle count updated: {count}/5")
                    except Exception as e:
                        print(f"[PYTHON] ⚠️ Could not parse bottle count: {e}")


                # ✅ VALIDATION ERRORS - Update UI instead of popup
                if "INVALID_WEIGHT" in line or "❌ INVALID_WEIGHT" in line:
                    root.after(0, lambda: status_label.config(
                        text="❌ Item not accepted.\nPlease insert plastic bottles only",
                        fg=COLOR_ERROR
                    ))
                    print("[PYTHON] ❌ Invalid weight detected")
                    # Reset status after 5 seconds
                    root.after(5000, lambda: status_label.config(
                        text="Insert plastic bottles to enable printing",
                        fg=COLOR_TEXT
                    ))
               
                if "INVALID_SIZE" in line or "❌ INVALID_SIZE" in line:
                    root.after(0, lambda: status_label.config(
                        text="❌ Item not accepted.\nPlease insert plastic bottles only.",
                        fg=COLOR_ERROR
                    ))
                    print("[PYTHON] ❌ Invalid size detected")
                    # Reset status after 5 seconds
                    root.after(5000, lambda: status_label.config(
                        text="Insert plastic bottles to enable printing",
                        fg=COLOR_TEXT
                    ))


                if "PRINT_ALLOWED" in line and not printing_enabled and not print_in_progress:
                    printing_enabled = True
                    root.after(0, unlock_printing)
               
                # Listen for Arduino print button presses
                if "PRINT_BW" in line and printing_enabled and selected_pdf and not print_job_started:
                    print("[ARDUINO] 🖨️ BW button pressed")
                    root.after(0, print_bw)
               
                if "PRINT_COLOR" in line and printing_enabled and selected_pdf and not print_job_started:
                    print("[ARDUINO] 🖨️ COLOR button pressed")
                    root.after(0, print_color)


                # Handle YES/NO buttons - page limit takes priority over inactivity
                if "YES_PRESSED" in line:
                    if page_limit_pending:
                        print("[ARDUINO] ✅ YES button pressed (page limit)")
                        root.after(0, accept_pending_pdf)
                    elif prompt_active:
                        print("[ARDUINO] ✅ YES button pressed (inactivity prompt)")
                        root.after(0, handle_yes_response)


                if "NO_PRESSED" in line:
                    if page_limit_pending:
                        print("[ARDUINO] ❌ NO button pressed (page limit)")
                        root.after(0, reject_pending_pdf)
                    elif prompt_active:
                        print("[ARDUINO] ❌ NO button pressed (inactivity prompt)")
                        root.after(0, handle_no_response)


        except Exception as e:
            if hardware_connected:
                hardware_connected = False
                root.after(0, lambda: status_label.config(
                    text="⚠️ Arduino hardware not connected!\nPlease check the USB connection",
                    fg=COLOR_ERROR
                ))
                print(f"[ARDUINO] ❌ Disconnected: {e}")
            time.sleep(3)  # 🔁 retry instead of crashing




# =========================
# IMPROVED FSQUIRT AUTOMATION
# =========================
def find_window_by_title_partial(partial_title):
    """Find window handle by partial title match"""
    def callback(hwnd, windows):
        if win32gui.IsWindowVisible(hwnd):
            title = win32gui.GetWindowText(hwnd)
            if partial_title.lower() in title.lower():
                windows.append(hwnd)
        return True
   
    windows = []
    win32gui.EnumWindows(callback, windows)
    return windows[0] if windows else None




def hide_window(partial_title):
    """Hide a window by minimizing it off-screen"""
    hwnd = find_window_by_title_partial(partial_title)
    if hwnd:
        try:
            # Move window off-screen instead of minimizing (cleaner)
            win32gui.SetWindowPos(hwnd, 0, -3000, -3000, 0, 0, 0x0001)
            print(f"[DEBUG] Hidden window: {partial_title}")
            return True
        except Exception as e:
            print(f"[DEBUG] Could not hide window: {e}")
    return False




def get_window_text_content(hwnd):
    """
    Get all text content from a window and its child controls
    """
    try:
        import win32gui
       
        text_content = []
       
        def callback(child_hwnd, texts):
            try:
                text = win32gui.GetWindowText(child_hwnd)
                if text:
                    texts.append(text.lower())
            except:
                pass
            return True
       
        # Get main window text
        main_text = win32gui.GetWindowText(hwnd)
        if main_text:
            text_content.append(main_text.lower())
       
        # Get all child window texts
        win32gui.EnumChildWindows(hwnd, callback, text_content)
       
        return " ".join(text_content)
    except:
        return ""




def is_save_dialog(hwnd):
    """
    Check if fsquirt window is on the "Save the received file" screen
    """
    content = get_window_text_content(hwnd)
   
    # ✅ DEBUG: Print actual content
    print(f"[DEBUG] Window content (first 400 chars): '{content[:400]}'...")
   
    # ✅ KEY INSIGHT: Windows keeps old screen text in memory
    # We need to check if "save the file" appears AFTER "receiving..."
    # This means we've moved past the receiving screen
   
    save_text = "save the file to the location below"
    receiving_text = "receiving..."
   
    has_save_text = save_text in content
    has_receiving_text = receiving_text in content
   
    # If both exist, check which comes first
    if has_save_text and has_receiving_text:
        save_pos = content.find(save_text)
        receiving_pos = content.find(receiving_text)
       
        # We're on save screen if save text appears AFTER receiving text
        is_save = save_pos > receiving_pos
        print(f"[DEBUG] Both texts found - save_pos={save_pos}, receiving_pos={receiving_pos}, is_save={is_save}")
        return is_save
   
    elif has_save_text and not has_receiving_text:
        # Only save text, definitely on save screen
        print("[DEBUG] Only save text found - is_save=True")
        return True
   
    else:
        # No save text, not on save screen
        print(f"[DEBUG] No save text - has_save={has_save_text}, has_receiving={has_receiving_text}, is_save=False")
        return False




def click_finish_button():
    """
    Clicks the Finish button using keyboard navigation
    More reliable than mouse for kiosk setups
    """
    print("[DEBUG] click_finish_button() CALLED")
   
    max_attempts = 10
    attempt = 0
   
    while attempt < max_attempts:
        attempt += 1
        print(f"[DEBUG] Attempt {attempt}/{max_attempts}")
       
        # Find fsquirt window
        hwnd = find_window_by_title_partial("Bluetooth File Transfer")
       
        if hwnd:
            # ✅ CHECK: Is this the "Save" dialog?
            if not is_save_dialog(hwnd):
                print("[DEBUG] Not on Save dialog yet, skipping...")
                time.sleep(0.5)
                continue
           
            try:
                # Bring window to foreground
                win32gui.SetForegroundWindow(hwnd)
                time.sleep(0.5)
               
                # ✅ KEYBOARD NAVIGATION - No mouse needed!
                print("[DEBUG] Using keyboard to navigate to Finish button...")
               
                # Tab forward to reach Finish button
                # Typical order: Browse button -> Finish button -> Cancel button
                pyautogui.press('tab')
                time.sleep(0.2)
               
                # Press Enter to click Finish
                pyautogui.press('enter')
                time.sleep(0.3)
               
                print("[DEBUG] Finish button clicked via keyboard!")
                return True
               
            except Exception as e:
                print(f"[ERROR] Failed to navigate/click: {e}")
       
        time.sleep(0.5)
   
    print("[ERROR] Could not find/click Finish button after 10 attempts")
    return False




def auto_confirm_fsquirt_thread():
    """
    Background thread that:
    1. Hides fsquirt windows
    2. Updates UI with transfer status
    3. Auto-clicks Finish when ready
    """
    print("[DEBUG] auto_confirm_fsquirt_thread STARTED")
   
    # Wait a bit for fsquirt to appear
    time.sleep(2)
   
    max_wait = 30  # wait up to 30 seconds
    start_time = time.time()
   
    while time.time() - start_time < max_wait:
        hwnd = find_window_by_title_partial("Bluetooth File Transfer")
       
        if hwnd:
            # Hide the window
            hide_window("Bluetooth File Transfer")
           
            # Check window content to determine status
            content = get_window_text_content(hwnd)
           
            if "waiting for a connection" in content:
                # Status: Waiting
                root.after(0, lambda: status_label.config(
                    text="⏳ Waiting for a PDF file to be sent via Bluetooth...",
                    fg=COLOR_ACCENT
                ))
           
            elif "receiving" in content and "save the file" not in content:
                # Status: Receiving file
                root.after(0, lambda: status_label.config(
                    text="📥 Receiving file...",
                    fg=COLOR_ACCENT
                ))
           
            elif is_save_dialog(hwnd):
                # Status: Ready to save - auto-click Finish
                root.after(0, lambda: status_label.config(
                    text="📥 File received, saving...",
                    fg=COLOR_ACCENT
                ))
               
                if click_finish_button():
                    print("[DEBUG] Successfully auto-confirmed fsquirt!")
                    return
       
        time.sleep(0.5)
   
    print("[DEBUG] auto_confirm_fsquirt_thread TIMEOUT")




# =========================
# PAGE LIMIT PROMPT (Arduino YES/NO)
# =========================
def show_page_limit_prompt(pdf_path, filename, pages):
    """Show page limit warning on kiosk screen, wait for Arduino YES/NO"""
    global page_limit_pending, pending_pdf_path, pending_pdf_filename


    cancel_all_timers()  # Pause inactivity while user decides


    page_limit_pending = True
    pending_pdf_path = pdf_path
    pending_pdf_filename = filename


    status_label.config(
        text=f"⚠️ This file has {pages} pages.\n"
             f"Only the first {MAX_PAGES} pages will be printed.\n\n"
             f"Press YES to proceed or NO to cancel",
        fg=COLOR_WARNING
    )
    countdown_label.config(text="", fg=COLOR_WARNING)
    file_label.config(text=filename)
    print(f"[PYTHON] ⚠️ Page limit prompt shown for {filename} ({pages} pages)")




def accept_pending_pdf():
    """User pressed YES on page limit prompt — accept the PDF"""
    global page_limit_pending, pending_pdf_path, pending_pdf_filename


    if not page_limit_pending:
        return


    pdf_path = pending_pdf_path
    filename = pending_pdf_filename


    page_limit_pending = False
    pending_pdf_path = None
    pending_pdf_filename = None


    print(f"[PYTHON] ✅ User accepted page limit for {filename}")
    accept_bluetooth_pdf(pdf_path, filename)




def reject_pending_pdf():
    """User pressed NO on page limit prompt — reject the PDF and resume waiting"""
    global page_limit_pending, pending_pdf_path, pending_pdf_filename


    if not page_limit_pending:
        return


    print(f"[PYTHON] ❌ User rejected page limit for {pending_pdf_filename}")


    page_limit_pending = False
    pending_pdf_path = None
    pending_pdf_filename = None


    file_label.config(text="No file selected")
    status_label.config(
        text="⏳ Waiting for a PDF file to be sent via Bluetooth...",
        fg=COLOR_ACCENT
    )
    countdown_label.config(text="")


    # Resume inactivity timer
    start_inactivity_timer()




def accept_bluetooth_pdf(pdf_path, filename):
    """Accept a PDF (called directly or after page limit YES)"""
    global selected_pdf, bluetooth_session_active, prompt_active, prompt_count


    if selected_pdf is not None:
        return


    selected_pdf = pdf_path
    print(f"[PYTHON] ✅ PDF accepted via Bluetooth: {filename}")
    bluetooth_session_active = False
    prompt_active = False
    prompt_count = 0  # Reset prompt count for PRINT phase
    cancel_all_timers()  # Stop Bluetooth-phase prompts

    # Kill fsquirt - no longer needed after file is received
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", "fsquirt.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        print("[PYTHON] 🔄 Killed fsquirt after PDF accepted")
    except Exception:
        pass
    countdown_label.config(text="✅ PDF received!", fg=COLOR_SUCCESS)
    file_label.config(text=filename)
    status_label.config(
        text="PDF received via Bluetooth ✅\nPress PRINT B&W or PRINT COLORED",
        fg=COLOR_SUCCESS
    )
    # Start inactivity timer for PRINT button phase
    start_inactivity_timer()




# =========================
# UI FUNCTIONS
# =========================
def unlock_printing():
    global printing_enabled, bluetooth_session_active, prompt_count, prompt_active
    printing_enabled = True
    bluetooth_session_active = True
    prompt_count = 0
    prompt_active = False


    status_label.config(
        text="⏳ Waiting for a PDF file to be sent via Bluetooth...",
        fg=COLOR_ACCENT
    )
    countdown_label.config(text="")
    print_bw_btn.config(state=tk.NORMAL, bg="#333333")
    print_color_btn.config(state=tk.NORMAL, bg=COLOR_PRIMARY)


    # Start Bluetooth receive
    start_bluetooth_receive()


    # Start inactivity timer (prompts "Are you still there?" after 60s)
    start_inactivity_timer()




def reset_system():
    global printing_enabled, selected_pdf, bottle_count, ser
    global prompt_count, prompt_active, bluetooth_session_active
    global page_limit_pending, pending_pdf_path, pending_pdf_filename
    global print_in_progress, print_job_started


    cancel_all_timers()


    # Send PRINT_DONE to Arduino so it resets bottleCount to 0
    try:
        if ser and ser.is_open:
            ser.write(b"PRINT_DONE\n")
            ser.flush()
            print("[PYTHON] 📤 Sent PRINT_DONE to Arduino (reset)")
    except Exception as e:
        print(f"[PYTHON] ⚠️ Could not send PRINT_DONE on reset: {e}")


    # Kill any lingering fsquirt process
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", "fsquirt.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
    except Exception:
        pass


    printing_enabled = False
    selected_pdf = None
    bottle_count = 0
    prompt_count = 0
    prompt_active = False
    bluetooth_session_active = False
    page_limit_pending = False
    pending_pdf_path = None
    pending_pdf_filename = None
    print_in_progress = False
    print_job_started = False


    status_label.config(text="Insert plastic bottles to enable printing", fg=COLOR_TEXT)
    file_label.config(text="No file selected", fg=COLOR_TEXT_LIGHT)
    bottle_counter_label.config(text="Bottles: 0/5")
    countdown_label.config(text="")
    # Reset bottle progress bar
    update_bottle_progress(0)


    print_bw_btn.config(state=tk.DISABLED, bg=COLOR_DISABLED_BG)
    print_color_btn.config(state=tk.DISABLED, bg=COLOR_DISABLED_BG)


    print("[PYTHON] 🔄 System reset complete")




def print_bw():
    global color_mode
    color_mode = "BW"
    print_pdf()




def print_color():
    global color_mode
    color_mode = "COLOR"
    print_pdf()




# =========================
# PRINT FUNCTION
# =========================
def print_job_thread(printer_name):
    """
    Background thread that:
    1. Prints the PDF silently via SumatraPDF
    2. Waits for Canon printer window to close (printing done)
    3. Resets the system
    """
    global print_in_progress, print_job_started
    print_in_progress = True

    # Update UI
    root.after(0, lambda: status_label.config(
        text="🖨️ Printing in progress...\nPlease wait for the printer to finish",
        fg=COLOR_ACCENT
    ))

    try:
        # Build SumatraPDF silent print command
        cmd = [
            SUMATRA_PATH,
            "-print-to", printer_name,
            "-silent",
            "-print-settings", f"fit,1-{MAX_PAGES}",
            selected_pdf
        ]
        print(f"[PYTHON] 🖨️ SumatraPDF command: {cmd}")

        # Run SumatraPDF - it prints silently and exits
        result = subprocess.run(
            cmd,
            timeout=120,  # 2 minute timeout
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        print(f"[PYTHON] ✅ SumatraPDF exited with code: {result.returncode}")

    except subprocess.TimeoutExpired:
        print("[PYTHON] ⚠️ SumatraPDF timeout (2 min)")
    except Exception as e:
        print(f"[PYTHON] ❌ SumatraPDF error: {e}")

    # Wait for Canon printer window to appear then disappear
    print("[PYTHON] ⏳ Waiting for Canon printer window...")
    canon_window_appeared = False
    for _ in range(30):  # Wait up to 15 seconds for it to appear
        if find_window_by_title_partial("Canon"):
            canon_window_appeared = True
            print("[PYTHON] ✅ Canon printer window detected")
            hide_window("Canon")
            break
        time.sleep(0.5)

    if canon_window_appeared:
        print("[PYTHON] ⏳ Waiting for printing to complete...")
        max_print_wait = 300  # 5 minutes max
        start_wait = time.time()
        while time.time() - start_wait < max_print_wait:
            hide_window("Canon")
            if not find_window_by_title_partial("Canon"):
                print("[PYTHON] ✅ Canon printer window closed - printing complete")
                break
            time.sleep(2)
        else:
            print("[PYTHON] ⚠️ Print wait timeout (5 min), resetting anyway")
    else:
        print("[PYTHON] ⚠️ Canon window not detected, waiting 10s safety delay")
        time.sleep(10)

    # Done - update UI and reset
    root.after(0, lambda: status_label.config(
        text="✅ Printing complete!",
        fg=COLOR_SUCCESS
    ))
    time.sleep(2)

    print_in_progress = False
    print_job_started = False
    send_print_done_and_reset()




def send_print_done_and_reset():
    """Delete PDF and reset the system (reset_system sends PRINT_DONE to Arduino)"""
    global selected_pdf


    # Delete PDF after print is confirmed complete
    try:
        if selected_pdf and os.path.exists(selected_pdf):
            os.remove(selected_pdf)
            print(f"[PYTHON] 🗑️ Deleted PDF: {selected_pdf}")
    except Exception as e:
        print(f"[PYTHON] ⚠️ Could not delete PDF: {e}")


    # Reset the system (this also sends PRINT_DONE to Arduino)
    root.after(0, reset_system)




# =========================
# PRINTER AUTO-DETECTION
# =========================
def detect_printers():
    """Auto-detect Canon TS200 series printers by scanning installed printers"""
    global COLOR_PRINTER, BW_PRINTER

    printers = [p[2] for p in win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS)]
    print(f"[PYTHON] 🖨️ Installed printers: {printers}")

    for name in printers:
        lower = name.lower()
        # Match BW/XPS printer
        if "ts200" in lower and ("xps" in lower or "b&w" in lower or "bw" in lower):
            BW_PRINTER = name
            print(f"[PYTHON] ✅ B&W printer detected: {name}")
        # Match color printer (Canon TS200 without XPS/BW)
        elif "ts200" in lower:
            COLOR_PRINTER = name
            print(f"[PYTHON] ✅ Color printer detected: {name}")

    # Fallback: if only one Canon printer found, use it for both
    if COLOR_PRINTER and not BW_PRINTER:
        BW_PRINTER = COLOR_PRINTER
        print(f"[PYTHON] ⚠️ No dedicated B&W printer, using: {COLOR_PRINTER}")
    elif BW_PRINTER and not COLOR_PRINTER:
        COLOR_PRINTER = BW_PRINTER
        print(f"[PYTHON] ⚠️ No dedicated color printer, using: {BW_PRINTER}")

    if not COLOR_PRINTER and not BW_PRINTER:
        print(f"[PYTHON] ❌ No Canon TS200 printers found! Available: {printers}")
        return False
    return True


# =========================
# PRINTER STATUS CHECK
# =========================
def check_printer_status(printer_name):
    """Check printer status and return error message if any, or None if OK"""
    try:
        handle = win32print.OpenPrinter(printer_name)
        try:
            printer_info = win32print.GetPrinter(handle, 2)
            status = printer_info['Status']


            errors = []
            if status & 0x00000008:  # PRINTER_STATUS_PAPER_JAM
                errors.append("🔧 Paper jam detected")
            if status & 0x00000010:  # PRINTER_STATUS_PAPER_OUT
                errors.append("📄 Out of paper")
            if status & 0x00000040:  # PRINTER_STATUS_PAPER_PROBLEM
                errors.append("📄 Paper problem")
            if status & 0x00000080:  # PRINTER_STATUS_OFFLINE
                errors.append("🔌 Printer is offline")
            if status & 0x00000002:  # PRINTER_STATUS_ERROR
                errors.append("❌ Printer error")
            if status & 0x00040000:  # PRINTER_STATUS_NO_TONER
                errors.append("🖋️ Out of ink")
            if status & 0x00020000:  # PRINTER_STATUS_TONER_LOW
                errors.append("🖋️ Low ink warning")
            if status & 0x00400000:  # PRINTER_STATUS_DOOR_OPEN
                errors.append("🚪 Printer door is open")
            if status & 0x00100000:  # PRINTER_STATUS_USER_INTERVENTION
                errors.append("⚠️ Printer needs attention")


            if errors:
                return "\n".join(errors)
            return None
        finally:
            win32print.ClosePrinter(handle)
    except Exception as e:
        # List available printers in error for diagnostics
        try:
            available = [p[2] for p in win32print.EnumPrinters(win32print.PRINTER_ENUM_LOCAL | win32print.PRINTER_ENUM_CONNECTIONS)]
            print(f"[PYTHON] 📋 Available printers: {available}")
        except:
            available = []
        return f"🔌 Printer not found: {printer_name}\nAvailable: {', '.join(available) if available else 'None'}"




def print_pdf():
    global selected_pdf, ser, print_job_started


    if print_job_started:
        print("[PYTHON] ⚠️ Print job already started, ignoring duplicate")
        return


    if not selected_pdf:
        status_label.config(
            text="❌ No PDF selected",
            fg=COLOR_ERROR
        )
        return


    # Cancel inactivity timers - user is actively printing
    cancel_all_timers()


    print_bw_btn.config(state=tk.DISABLED)
    print_color_btn.config(state=tk.DISABLED)


    # ✅ Select printer based on user choice
    if color_mode == "BW":
        printer_name = BW_PRINTER
    else:
        printer_name = COLOR_PRINTER

    if not printer_name:
        # Try to detect printers again
        detect_printers()
        printer_name = BW_PRINTER if color_mode == "BW" else COLOR_PRINTER

    if not printer_name:
        status_label.config(
            text="❌ No Canon TS200 printer found!\nPlease install the printer driver",
            fg=COLOR_ERROR
        )
        print("[PYTHON] ❌ No printer detected")
        root.after(5000, reset_system)
        return

    print(f"[PYTHON] 🖨️ Using printer: {printer_name}")


    # Check printer status before printing
    printer_error = check_printer_status(printer_name)
    if printer_error:
        status_label.config(
            text=f"🖨️ Printer Error:\n{printer_error}",
            fg=COLOR_ERROR
        )
        print(f"[PYTHON] ❌ Printer error: {printer_error}")
        root.after(5000, reset_system)
        return


    print_job_started = True


    try:
        print(f"[PYTHON] 🖨️ Starting print job: {selected_pdf}")
        print(f"[PYTHON] 🖨️ SumatraPDF path: {SUMATRA_PATH}")

        # Verify SumatraPDF exists
        if not os.path.exists(SUMATRA_PATH):
            raise FileNotFoundError(f"SumatraPDF not found at: {SUMATRA_PATH}")

        # Start print thread
        def safe_print_job():
            global print_in_progress, print_job_started
            try:
                print_job_thread(printer_name)
            except Exception as e:
                print(f"[PYTHON] ❌ Print thread crashed: {e}")
                print_in_progress = False
                print_job_started = False
                send_print_done_and_reset()
        threading.Thread(target=safe_print_job, daemon=True).start()


        # PDF deletion is handled in send_print_done_and_reset after print completes


    except Exception as e:
        print(f"[PYTHON] ❌ Print error: {e}")
        status_label.config(
            text=f"❌ Print error: {e}",
            fg=COLOR_ERROR
        )
        print_job_started = False
        reset_system()




# =========================
# INACTIVITY PROMPT SYSTEM
# =========================
def start_inactivity_timer():
    """Start/restart the 60-second inactivity timer"""
    global inactivity_timer_id
    cancel_all_timers()
    inactivity_timer_id = root.after(
        INACTIVITY_TIMEOUT_MS, show_still_there_prompt
    )
    print(f"[PYTHON] ⏱️ Inactivity timer started ({INACTIVITY_TIMEOUT_MS // 1000}s)")




def show_still_there_prompt():
    """Show 'Are you still there?' prompt after inactivity"""
    global prompt_active, prompt_timeout_id, inactivity_timer_id
    inactivity_timer_id = None
    prompt_active = True


    # Context-aware prompt message
    if selected_pdf is not None:
        phase_hint = "Press PRINT to print your file, or"
    else:
        phase_hint = "Send your PDF via Bluetooth, or"


    status_label.config(
        text=f"Are you still there?\n{phase_hint} press YES to continue / NO to cancel",
        fg=COLOR_WARNING
    )
    countdown_label.config(
        text=f"⚠️ Auto-reset in 60s (Asked {prompt_count + 1}/{MAX_PROMPT_COUNT} times)",
        fg=COLOR_WARNING
    )
    print(f"[PYTHON] ❓ Are you still there? (prompt #{prompt_count + 1}/{MAX_PROMPT_COUNT})")


    # Auto-reset if no response within timeout
    prompt_timeout_id = root.after(
        PROMPT_RESPONSE_TIMEOUT_MS, handle_no_response
    )




def handle_yes_response():
    """User pressed YES - give another minute"""
    global prompt_count, prompt_active


    if not prompt_active:
        return


    prompt_active = False
    prompt_count += 1


    if prompt_count >= MAX_PROMPT_COUNT:
        print(f"[PYTHON] ⏱️ Max prompts ({MAX_PROMPT_COUNT}) reached without PDF - resetting")
        countdown_label.config(
            text="⏱️ Session expired - too many extensions", fg=COLOR_ERROR
        )
        root.after(2000, reset_system)
        return


    print(f"[PYTHON] ✅ User confirmed active (YES #{prompt_count}/{MAX_PROMPT_COUNT})")


    # Show context-aware status depending on current phase
    if selected_pdf is not None:
        status_label.config(
            text="PDF received via Bluetooth ✅\nPress PRINT B&W or PRINT COLORED",
            fg=COLOR_SUCCESS
        )
    else:
        status_label.config(
            text="⏳ Waiting for a PDF file to be sent via Bluetooth...",
            fg=COLOR_ACCENT
        )


    countdown_label.config(
        text=f"✅ Extended ({prompt_count}/{MAX_PROMPT_COUNT})",
        fg=COLOR_SUCCESS
    )
    start_inactivity_timer()




def handle_no_response():
    """User pressed NO or did not respond - reset session"""
    global prompt_active


    prompt_active = False
    cancel_all_timers()


    print("[PYTHON] ❌ User inactive or declined - resetting session")
    countdown_label.config(text="⏱️ Session ended", fg=COLOR_ERROR)
    root.after(1000, reset_system)




def cancel_all_timers():
    """Cancel all pending inactivity/prompt timers"""
    global inactivity_timer_id, prompt_timeout_id


    if inactivity_timer_id is not None:
        root.after_cancel(inactivity_timer_id)
        inactivity_timer_id = None


    if prompt_timeout_id is not None:
        root.after_cancel(prompt_timeout_id)
        prompt_timeout_id = None




def wait_for_file_complete(path, timeout=10):
    last_size = -1
    start = time.time()


    while time.time() - start < timeout:
        try:
            size = os.path.getsize(path)
            if size == last_size and size > 0:
                return True
            last_size = size
        except FileNotFoundError:
            pass
        time.sleep(0.5)


    return False




def is_fsquirt_running():
    try:
        output = subprocess.check_output(
            ["tasklist"],
            creationflags=subprocess.CREATE_NO_WINDOW
        ).decode(errors="ignore")


        return "fsquirt.exe" in output.lower()
    except:
        return False




# =========================
# BLUETOOTH RECEIVE
# =========================
def start_bluetooth_receive():
    global fsquirt_process, auto_confirm_thread
    # Kill any existing fsquirt instances to prevent duplicates
    try:
        subprocess.run(
            ["taskkill", "/F", "/IM", "fsquirt.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        print("[PYTHON] 🔄 Killed existing fsquirt instances")
        time.sleep(0.5)  # Brief pause to let process fully terminate
    except Exception:
        pass


    try:
        fsquirt_process = subprocess.Popen(
            ["fsquirt.exe", "-receive"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )


        # Start auto-confirm thread (only if not already running)
        if auto_confirm_thread is None or not auto_confirm_thread.is_alive():
            auto_confirm_thread = threading.Thread(target=auto_confirm_fsquirt_thread, daemon=True)
            auto_confirm_thread.start()


    except Exception as e:
        print(f"[PYTHON] ❌ Failed to start Bluetooth receive: {e}")




# =========================
# ENSURE BLUETOOTH RECEIVE
# =========================
def ensure_bluetooth_receive():
    global fsquirt_process, auto_confirm_thread
    if printing_enabled and bluetooth_session_active:
        # Check if fsquirt is still running using stored process (avoids expensive tasklist)
        fsquirt_alive = (fsquirt_process is not None
                         and fsquirt_process.poll() is None)


        if not fsquirt_alive:
            try:
                # Kill any stale fsquirt processes first
                subprocess.run(
                    ["taskkill", "/F", "/IM", "fsquirt.exe"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )
                time.sleep(0.3)


                fsquirt_process = subprocess.Popen(
                    ["fsquirt.exe", "-receive"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except Exception as e:
                print(f"[PYTHON] ⚠️ Could not restart fsquirt: {e}")


        # Always ensure auto-confirm thread is running while session is active
        # (it times out after 30s, so we need to restart it to keep monitoring)
        if auto_confirm_thread is None or not auto_confirm_thread.is_alive():
            auto_confirm_thread = threading.Thread(target=auto_confirm_fsquirt_thread, daemon=True)
            auto_confirm_thread.start()
            print("[PYTHON] 🔄 Restarted auto-confirm thread")


        # Continuously hide Bluetooth windows
        hide_window("Bluetooth File Transfer")


    root.after(3000, ensure_bluetooth_receive)  # Check every 3 seconds




# =========================
# BLUETOOTH LISTENER    
# =========================  
def bluetooth_listener():
    global selected_pdf


    if not os.path.exists(BLUETOOTH_FOLDER):
        print("Bluetooth folder does not exist:", BLUETOOTH_FOLDER)
        return


    known_files = set(os.listdir(BLUETOOTH_FOLDER))


    while True:
        time.sleep(1)


        current_files = set(os.listdir(BLUETOOTH_FOLDER))
        new_files = current_files - known_files


        for file in new_files:
            if not printing_enabled or not bluetooth_session_active:
                continue


            if not file.lower().endswith(".pdf"):
                print(f"[PYTHON] ⚠️ Non-PDF file received: {file}")
                root.after(0, lambda f=file: status_label.config(
                    text=f"❌ Invalid file: {f}\nOnly PDF files are accepted",
                    fg=COLOR_ERROR
                ))
                # Only revert status if no PDF was accepted in the meantime
                root.after(5000, lambda: (
                    status_label.config(
                        text="⏳ Waiting for a PDF file to be sent via Bluetooth...",
                        fg=COLOR_ACCENT
                    ) if selected_pdf is None and bluetooth_session_active else None
                ))
                continue


            pdf_path = os.path.join(BLUETOOTH_FOLDER, file)


            # ⏳ wait until Bluetooth finishes writing the file
            if not wait_for_file_complete(pdf_path):
                print("[PYTHON] ⚠️ File incomplete, skipping:", file)
                continue


            # Validate file size
            try:
                if os.path.getsize(pdf_path) > MAX_FILE_SIZE_MB * 1024 * 1024:
                    print(f"[PYTHON] ❌ File too large: {file}")
                    root.after(0, lambda: status_label.config(
                        text=f"❌ File too large (max {MAX_FILE_SIZE_MB} MB)",
                        fg=COLOR_ERROR
                    ))
                    # Only revert status if no PDF was accepted in the meantime
                    root.after(5000, lambda: (
                        status_label.config(
                            text="⏳ Waiting for a PDF file to be sent via Bluetooth...",
                            fg=COLOR_ACCENT
                        ) if selected_pdf is None and bluetooth_session_active else None
                    ))
                    continue
            except Exception as e:
                print(f"[PYTHON] ⚠️ Could not check file size: {e}")


            try:
                reader = PdfReader(pdf_path)
                pages = len(reader.pages)
            except Exception as e:
                print("PDF read error:", e)
                continue


            def handle_pdf(p=pdf_path, f=file, pg=pages):
                global selected_pdf, bluetooth_session_active, prompt_active


                if selected_pdf is not None:
                    return  # accept only first PDF


                if pg > MAX_PAGES:
                    show_page_limit_prompt(p, f, pg)
                    return


                accept_bluetooth_pdf(p, f)


            root.after(0, handle_pdf)


        known_files = current_files




# =========================
# BOTTLE PROGRESS HELPER
# =========================
def update_bottle_progress(count):
    """Update the visual bottle progress bar"""
    for i in range(5):
        if i < count:
            bottle_slots[i].config(bg=COLOR_PRIMARY, text="♻")
        else:
            bottle_slots[i].config(bg="#E0E0E0", text="○")




# =========================
# TKINTER UI
# =========================
root = tk.Tk()
root.title("Bottle2Print Kiosk")
root.attributes("-fullscreen", True)
root.configure(bg=COLOR_BG)
root.protocol("WM_DELETE_WINDOW", lambda: None)


# ===== MAIN CONTAINER (centered) =====
main_frame = tk.Frame(root, bg=COLOR_BG)
main_frame.place(relx=0.5, rely=0.5, anchor="center")


# ===== LOGO =====
try:
    logo_path = resource_path("Bottle2Print2.png")
    logo_img_raw = Image.open(logo_path)
    logo_img_raw = logo_img_raw.resize((640, 360), Image.LANCZOS)
    logo_img = ImageTk.PhotoImage(logo_img_raw)
    logo_label = tk.Label(main_frame, image=logo_img, bg=COLOR_BG)
    logo_label.image = logo_img  # Prevent garbage collection
    logo_label.pack(pady=(0, 0))
except Exception as e:
    print(f"[PYTHON] ⚠️ Could not load logo: {e}")
    # Fallback text title
    tk.Label(
        main_frame, text="Bottle2Print",
        font=("Arial", 36, "bold"), fg=COLOR_PRIMARY_DARK, bg=COLOR_BG
    ).pack(pady=(0, 5))


# ===== SUBTITLE =====
subtitle = tk.Label(
    main_frame,
    text="Reverse Vending Machine",
    font=("Arial", 30, "bold"),
    fg=COLOR_TEXT_LIGHT,
    bg=COLOR_BG
)
subtitle.pack(pady=(0, 12))


# ===== CARD PANEL =====
card = tk.Frame(main_frame, bg=COLOR_CARD, relief="flat", bd=0,
                highlightbackground="#C8E6C9", highlightthickness=2)
card.pack(padx=40, pady=5, fill="x")


# ===== BOTTLE COUNTER LABEL =====
bottle_counter_label = tk.Label(
    card,
    text="Bottles: 0/5",
    font=("Arial", 20, "bold"),
    fg=COLOR_PRIMARY_DARK,
    bg=COLOR_CARD
)
bottle_counter_label.pack(pady=(20, 8))


# ===== BOTTLE PROGRESS BAR =====
progress_frame = tk.Frame(card, bg=COLOR_CARD)
progress_frame.pack(pady=(0, 15))


bottle_slots = []
for i in range(5):
    slot = tk.Label(
        progress_frame,
        text="○",
        font=("Arial", 22),
        width=3, height=1,
        bg="#E0E0E0",
        fg=COLOR_WHITE,
        relief="flat"
    )
    slot.pack(side="left", padx=4)
    bottle_slots.append(slot)


# ===== DIVIDER =====
tk.Frame(card, bg="#C8E6C9", height=2).pack(fill="x", padx=20, pady=5)


# ===== STATUS =====
status_label = tk.Label(
    card,
    text="Insert plastic bottles to enable printing",
    font=("Arial", 16),
    fg=COLOR_TEXT,
    bg=COLOR_CARD,
    wraplength=600,
    justify="center"
)
status_label.pack(pady=15)


# ===== SESSION STATUS =====
countdown_label = tk.Label(
    card,
    text="",
    font=("Arial", 13, "bold"),
    fg=COLOR_WARNING,
    bg=COLOR_CARD
)
countdown_label.pack(pady=(0, 5))


# ===== FILE LABEL =====
file_label = tk.Label(
    card,
    text="No file selected",
    font=("Arial", 12),
    fg=COLOR_TEXT_LIGHT,
    bg=COLOR_CARD
)
file_label.pack(pady=(0, 20))


# ===== BUTTONS FRAME =====
btn_frame = tk.Frame(main_frame, bg=COLOR_BG)
btn_frame.pack(pady=15)


print_bw_btn = tk.Button(
    btn_frame,
    text="⬛  PRINT B&W",
    font=("Arial", 17, "bold"),
    bg=COLOR_DISABLED_BG,
    fg=COLOR_WHITE,
    activebackground="#333333",
    activeforeground=COLOR_WHITE,
    width=16,
    height=2,
    relief="flat",
    cursor="hand2",
    state=tk.DISABLED,
    command=print_bw
)
print_bw_btn.pack(side="left", padx=10)


print_color_btn = tk.Button(
    btn_frame,
    text="🎨  PRINT COLOR",
    font=("Arial", 17, "bold"),
    bg=COLOR_DISABLED_BG,
    fg=COLOR_WHITE,
    activebackground=COLOR_PRIMARY_DARK,
    activeforeground=COLOR_WHITE,
    width=16,
    height=2,
    relief="flat",
    cursor="hand2",
    state=tk.DISABLED,
    command=print_color
)
print_color_btn.pack(side="left", padx=10)


# ===== FOOTER =====
footer = tk.Label(
    root,
    text="♻ Recycle bottles. Get free prints. Save the planet.",
    font=("Arial", 11, "italic"),
    fg=COLOR_PRIMARY,
    bg=COLOR_BG
)
footer.pack(side="bottom", pady=15)




# Auto-detect printers at startup
detect_printers()

threading.Thread(target=serial_listener, daemon=True).start()
threading.Thread(target=bluetooth_listener, daemon=True).start()


# ⚠️ REMOVE THIS LINE IN PRODUCTION - only for testing
# unlock_printing()


root.after(3000, ensure_bluetooth_receive)  # Check every 3 seconds


root.mainloop()


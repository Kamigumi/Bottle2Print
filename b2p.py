import tkinter as tk
from tkinter import filedialog, messagebox
import serial
import threading
import time
import os
from PyPDF2 import PdfReader
import win32print
import win32api
import win32con
import subprocess
import pyautogui


bluetooth_session_active = False

hardware_connected = False
COLOR_PRINTER = "Canon TS200 series"
BW_PRINTER = "Canon TS200 series XPS (B&W)"

SUPPORTS_COLOR_CONTROL = False
# =========================
# VALIDATION CONFIG
# =========================
MAX_FILE_SIZE_MB = 10
SESSION_TIMEOUT = 60  # seconds


# =========================
# BLUETOOTH CONFIG
# =========================
BLUETOOTH_FOLDER = r"C:\Users\Kamigumi\Documents\Bluetooth"


# =========================
# CONFIGURATION
# =========================
SERIAL_PORT = "COM7"
BAUD_RATE = 9600
MAX_PAGES = 5


# =========================
# GLOBAL STATE
# =========================
printing_enabled = False
selected_pdf = None
color_mode = "BW"
ser = None


# =========================
# SERIAL LISTENER
# =========================
def serial_listener():
    global printing_enabled, hardware_connected

    while True:
        try:
            ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1)
            time.sleep(2)

            hardware_connected = True
            root.after(0, lambda: status_label.config(
                text="Insert plastic bottles to enable printing",
                fg="red"
            ))

            while True:
                line = ser.readline().decode(errors="ignore").strip()

                if "PRINT_ALLOWED" in line and not printing_enabled:
                    printing_enabled = True
                    root.after(0, unlock_printing)

        except Exception:
            if hardware_connected:
                hardware_connected = False
                root.after(0, lambda: status_label.config(
                    text="Hardware disconnected ❌",
                    fg="red"
                ))
            time.sleep(3)  # 🔁 retry instead of crashing

# =========================
# FSQUIRT CONFIRMATION
# =========================
def press_enter_for_fsquirt():
    print("[DEBUG] press_enter_for_fsquirt() CALLED")

    time.sleep(3)

    try:
        print("[DEBUG] Attempting to send ENTER via pyautogui...")
        pyautogui.press('enter')
        print("[DEBUG] pyautogui.press('enter') EXECUTED")
    except Exception as e:
        print("[ERROR] pyautogui failed to send ENTER:", e)

    print("[DEBUG] press_enter_for_fsquirt() FINISHED")


# =========================
# BLUETOOTH RECEIVE
# =========================
def start_bluetooth_receive():
    try:
        subprocess.Popen(
            ["fsquirt.exe", "-receive"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
    except Exception as e:
        print("Failed to start Bluetooth receive:", e)

# =========================
# PDF PROCESSING
# =========================
def process_pdf(pdf_path):
    global selected_pdf


    if selected_pdf is not None:
        return  # Case 7: accept only first PDF


    if not pdf_path.lower().endswith(".pdf"):
        messagebox.showerror("Invalid File", "Only PDF files are allowed.")
        return


    if os.path.getsize(pdf_path) > MAX_FILE_SIZE_MB * 1024 * 1024:
        messagebox.showerror(
            "File Too Large",
            f"Maximum allowed file size is {MAX_FILE_SIZE_MB} MB."
        )
        return


    try:
        reader = PdfReader(pdf_path)
        pages = len(reader.pages)


        if pages == 0:
            messagebox.showerror("Invalid PDF", "The PDF file has no pages.")
            return


        if pages > MAX_PAGES:
            proceed = messagebox.askyesno(
                "Page Limit Exceeded",
                f"This file has {pages} pages.\n"
                f"Only the first {MAX_PAGES} pages will be printed.\n\n"
                "Do you want to proceed?"
            )
            if not proceed:
                return


        selected_pdf = pdf_path
        file_label.config(text=os.path.basename(pdf_path))
        status_label.config(text="PDF received ✅", fg="green")


    except Exception:
        messagebox.showerror(
            "Invalid PDF",
            "The selected file is corrupted or unsupported."
        )


# =========================
# UI FUNCTIONS
# =========================
def unlock_printing():
    global printing_enabled, bluetooth_session_active
    printing_enabled = True  # ✅ SYNC LOGIC WITH UI
    bluetooth_session_active = True

    status_label.config(
        text="Printing Unlocked ✅\nSend your PDF",
        fg="green"
    )
    print_bw_btn.config(state=tk.NORMAL)
    print_color_btn.config(state=tk.NORMAL)


    # 🔵 AUTO-START BLUETOOTH RECEIVE
    start_bluetooth_receive()

    root.after(SESSION_TIMEOUT * 1000, session_timeout)


def reset_system():
    global printing_enabled, selected_pdf
    printing_enabled = False
    selected_pdf = None


    status_label.config(text="Insert plastic bottles to enable printing", fg="red")
    file_label.config(text="No file selected")


    print_bw_btn.config(state=tk.DISABLED)
    print_color_btn.config(state=tk.DISABLED)



def upload_pdf():
    global selected_pdf


    file_path = filedialog.askopenfilename(
        filetypes=[("PDF Files", "*.pdf")]
    )


    if not file_path:
        return


    reader = PdfReader(file_path)
    pages = len(reader.pages)


    if pages > MAX_PAGES:
        proceed = messagebox.askyesno(
            "Page Limit Exceeded",
            f"This file has {pages} pages.\n"
            f"Only the first {MAX_PAGES} pages will be printed.\n\n"
            "Do you want to proceed?"
        )
        if not proceed:
            return


    selected_pdf = file_path
    file_label.config(text=os.path.basename(file_path))


def set_bw():
    global color_mode
    color_mode = "BW"
    bw_btn.config(relief=tk.SUNKEN)
    color_btn.config(relief=tk.RAISED)


def set_color():
    global color_mode
    color_mode = "COLOR"
    color_btn.config(relief=tk.SUNKEN)
    bw_btn.config(relief=tk.RAISED)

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
def print_pdf():
    global selected_pdf

    if not selected_pdf:
        messagebox.showerror("Error", "No PDF selected.")
        return

    print_bw_btn.config(state=tk.DISABLED)
    print_color_btn.config(state=tk.DISABLED)

    # ✅ Select printer based on user choice
    if color_mode == "BW":
        printer_name = BW_PRINTER
    else:
        printer_name = COLOR_PRINTER

    try:
        win32print.OpenPrinter(printer_name)
    except Exception:
        messagebox.showerror(
            "Printer Error",
            f"Printer '{printer_name}' not available ❌"
        )
        reset_system()
        return

    try:
        # Temporarily set selected printer as default
        win32print.SetDefaultPrinter(printer_name)

        win32api.ShellExecute(
            0,
            "printto",
            selected_pdf,
            f'"{printer_name}"',
            ".",
            0
        )

        messagebox.showinfo(
            "Printing",
            f"Printing started in {'B&W' if color_mode == 'BW' else 'Color'} mode."
        )

        try:
            os.remove(selected_pdf)
        except:
            pass

        reset_system()

    except Exception as e:
        messagebox.showerror("Printer Error", str(e))
        reset_system()

# =========================
# SESSION TIMEOUT
# =========================
def session_timeout():
    if printing_enabled and selected_pdf is None:
        reset_system()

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
# ENSURE BLUETOOTH RECEIVE
# =========================
def ensure_bluetooth_receive():
    if printing_enabled and bluetooth_session_active:
        if not is_fsquirt_running():
            try:
                subprocess.Popen(
                    ["fsquirt.exe", "-receive"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            except:
                pass

    root.after(10000, ensure_bluetooth_receive)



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
            if not printing_enabled:
                continue

            if not file.lower().endswith(".pdf"):
                continue

            pdf_path = os.path.join(BLUETOOTH_FOLDER, file)

            # ⏳ wait until Bluetooth finishes writing the file
            if not wait_for_file_complete(pdf_path):
                print("File incomplete, skipping:", file)
                continue

            try:
                reader = PdfReader(pdf_path)
                pages = len(reader.pages)
            except Exception as e:
                print("PDF read error:", e)
                continue

            def handle_pdf():
                global selected_pdf, bluetooth_session_active

                if selected_pdf is not None:
                    return  # accept only first PDF

                if pages > MAX_PAGES:
                    proceed = messagebox.askyesno(
                        "Page Limit Exceeded",
                        f"This file has {pages} pages.\n"
                        f"Only the first {MAX_PAGES} pages will be printed.\n\n"
                        "Do you want to proceed?"
                    )
                    if not proceed:
                        return

                selected_pdf = pdf_path
                print("[DEBUG] PDF accepted, attempting to auto-confirm fsquirt")
                press_enter_for_fsquirt()
                bluetooth_session_active = False
                file_label.config(text=file)
                status_label.config(text="PDF received via Bluetooth ✅", fg="green")

            root.after(0, handle_pdf)

        known_files = current_files
       
        print("Detected new files:", new_files)


# =========================
# TKINTER UI
# =========================
root = tk.Tk()
root.title("Bottle2Print Kiosk")
root.attributes("-fullscreen", True)
root.configure(bg="white")
root.protocol("WM_DELETE_WINDOW", lambda: None)


title = tk.Label(
    root,
    text="RVM Bottle2Print System",
    font=("Arial", 28, "bold"),
    bg="white"
)
title.pack(pady=30)


status_label = tk.Label(
    root,
    text="Insert plastic bottles to enable printing",
    font=("Arial", 18),
    fg="red",
    bg="white"
)
status_label.pack(pady=20)

file_label = tk.Label(
    root,
    text="No file selected",
    font=("Arial", 14),
    bg="white"
)
file_label.pack(pady=5)

print_bw_btn = tk.Button(
    root,
    text="PRINT B&W",
    font=("Arial", 20, "bold"),
    bg="black",
    fg="white",
    width=18,
    height=2,
    state=tk.DISABLED,
    command=print_bw
)
print_bw_btn.pack(pady=15)

print_color_btn = tk.Button(
    root,
    text="PRINT COLORED",
    font=("Arial", 20, "bold"),
    bg="green",
    fg="white",
    width=18,
    height=2,
    state=tk.DISABLED,
    command=print_color
)
print_color_btn.pack(pady=10)



threading.Thread(target=serial_listener, daemon=True).start()
threading.Thread(target=bluetooth_listener, daemon=True).start()
unlock_printing()
root.after(5000, ensure_bluetooth_receive)

root.mainloop()


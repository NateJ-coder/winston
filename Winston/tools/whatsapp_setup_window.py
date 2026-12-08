"""Single private input window for initial WhatsApp activation on Nathan's laptop."""
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import ttk
import webbrowser


def main():
    root = tk.Tk()
    root.title("Winston · Connect WhatsApp")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=24)
    frame.pack()
    ttk.Label(frame, text="Connect Winston to WhatsApp", font=("Segoe UI", 16)).pack(anchor="w")
    ttk.Label(frame, text="Copy the Account Auth Token from your Twilio account dashboard.").pack(anchor="w", pady=(12, 2))
    ttk.Button(frame, text="Open Twilio Console", command=lambda: webbrowser.open("https://console.twilio.com/")).pack(anchor="w")
    ttk.Label(frame, text="Account Auth Token").pack(anchor="w", pady=(14, 2))
    field = ttk.Entry(frame, show="•", width=50)
    field.pack(fill="x")
    revoke = tk.BooleanVar(value=False)
    checkbox = ttk.Checkbutton(frame, text="Also revoke the exposed Main key ending in 555f", variable=revoke)
    checkbox.pack(anchor="w", pady=(10, 0))
    message = tk.StringVar(value="Connecting securely to Winston…")
    ttk.Label(frame, textvariable=message, wraplength=420).pack(anchor="w", pady=(12, 8))
    button = ttk.Button(frame, text="Connect WhatsApp", state="disabled")
    button.pack(anchor="e")
    root.attributes("-topmost", True)
    root.after(1200, lambda: root.attributes("-topmost", False))
    field.focus_set()

    ssh = str(Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe")
    child = subprocess.Popen(
        [ssh, "-T", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=8",
         "-o", "ServerAliveInterval=30", "-o", "HostName=192.168.3.234", "winston-admin",
         "sudo -n /usr/bin/python3 -I ~/winston-whatsapp-launch/activate_whatsapp.py --account-token-stdin"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
    )
    updates = queue.Queue()
    def read():
        for line in child.stdout:
            updates.put(line.strip())
        updates.put(("exit", child.wait()))
    threading.Thread(target=read, daemon=True).start()
    def submit():
        value = field.get().strip()
        if len(value) != 32 or any(ch not in "0123456789abcdefABCDEF" for ch in value):
            message.set("Paste the 32-character Account Auth Token. The key SID starts with SK and belongs in a different field.")
            return
        button.state(["disabled"])
        try:
            child.stdin.write(json.dumps({"token": value, "revoke": revoke.get()}) + "\n")
            child.stdin.close()
        except OSError:
            message.set("The SSH session ended. Reopen setup.")
            return
        field.delete(0, "end")
        field.state(["disabled"])
        checkbox.state(["disabled"])
        message.set("Winston is checking the token and activating the gateway…")
    button.configure(command=submit)
    def poll():
        while not updates.empty():
            item = updates.get_nowait()
            if isinstance(item, tuple):
                if item[1] == 0:
                    message.set("The Pi gateway is ready. You can close this window.")
                elif not message.get().startswith(("Twilio returned", "WhatsApp configuration already", "Previous Twilio")):
                    message.set("Setup stopped. You can close this window and tell Nathan the gateway needs checking.")
                return
            if item == "READY_FOR_TOKEN":
                message.set("Winston is ready. Paste the token above and click Connect WhatsApp.")
                button.state(["!disabled"])
            elif item.startswith(("Twilio returned HTTP", "Previous Twilio key creation", "WhatsApp configuration already")):
                message.set(item)
        root.after(150, poll)
    def close():
        if child.poll() is None and not child.stdin.closed:
            child.stdin.close()
        root.destroy()
    root.protocol("WM_DELETE_WINDOW", close)
    poll()
    root.mainloop()


if __name__ == "__main__":
    main()

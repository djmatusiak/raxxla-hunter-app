"""The computer's own "choose a folder" window. Run by app.py as a process of its own
(see /api/journal-folder/browse); prints the folder, or nothing if you cancelled."""
import sys
import tkinter
from tkinter import filedialog

root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)      # the browser is in front, and would cover it
picked = filedialog.askdirectory(parent=root, title="Your Elite Dangerous journal folder", mustexist=True)
sys.stdout.buffer.write(str(picked or "").encode("utf-8"))

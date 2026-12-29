"""Offline desktop helper. No config loading, network, file output or terminal secrets."""

import time
import uuid

from app.security import passwords


def make_settings(password: str, repeat: str) -> dict[str, str]:
    if not 16 <= len(password) <= passwords.MAX_LENGTH or not password.strip() or password != repeat:
        raise ValueError("Enter the same private password twice (16–128 characters).")
    return {
        "OWNER_ACCOUNT_ID": str(uuid.uuid4()),
        "OWNER_ENROLLMENT_VERIFIER": passwords.hash_password_sync(password),
        "OWNER_ENROLLMENT_DEADLINE": str(int(time.time()) + 25 * 60),
    }


def main() -> None:
    import tkinter as tk
    from tkinter import ttk

    window = tk.Tk()
    window.title("NamasteParent · Private owner setup")
    panel = ttk.Frame(window, padding=20)
    panel.pack()
    note = ttk.Label(panel, text="Choose a unique password (16–128 characters). Confirm it below.")
    note.pack(anchor="w")
    first = ttk.Entry(panel, show="*", width=52, exportselection=False)
    repeat = ttk.Entry(panel, show="*", width=52, exportselection=False)
    for entry in (first, repeat):
        entry.pack(fill="x", pady=6)

    def generate():
        try:
            fields = make_settings(first.get(), repeat.get())
        except ValueError:
            note.configure(text="Check the length and make sure both passwords match.")
            return
        finally:
            first.delete(0, "end")
            repeat.delete(0, "end")
        first.destroy()
        repeat.destroy()
        button.destroy()
        note.configure(text="Private Render settings · paste individually, clear clipboard and close.")
        for name, value in fields.items():
            ttk.Label(panel, text=name).pack(anchor="w", pady=(10, 2))
            field = ttk.Entry(panel, width=65, exportselection=False)
            field.insert(0, value)
            field.configure(state="readonly")
            field.pack(fill="x")
        window.after(5 * 60 * 1000, window.destroy)

    button = ttk.Button(panel, text="Generate private settings", command=generate)
    button.pack(anchor="w")
    first.focus_set()
    window.mainloop()


if __name__ == "__main__":
    main()

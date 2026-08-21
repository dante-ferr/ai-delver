import customtkinter as ctk
from app.fonts import app_font


class ActionSequencePopup(ctk.CTkToplevel):
    """Popup showing the compressed action-change timeline for the selected run."""

    def __init__(self, master, timeline_text: str):
        from app_manager import app_manager

        parent = getattr(app_manager, "editor_app", None) or master
        super().__init__(parent)

        # Withdraw before dialog/transient hints are applied. Otherwise tiling WMs
        # (notably Hyprland) map the Toplevel as a normal tiled client and never
        # re-classify it when -type dialog is set afterwards.
        self.withdraw()
        self.transient(parent)
        try:
            self.attributes("-type", "dialog")
        except Exception:
            pass

        self.title("Action Sequence")
        self.geometry("420x520")
        self.minsize(320, 280)
        self.resizable(True, True)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkLabel(
            self,
            text="Action Sequence",
            font=app_font(size=16, weight="bold"),
            anchor="w",
        )
        header.grid(row=0, column=0, padx=16, pady=(14, 6), sticky="ew")

        self.textbox = ctk.CTkTextbox(self, wrap="none")
        self.textbox.grid(row=1, column=0, padx=16, pady=(0, 16), sticky="nsew")
        self.set_timeline(timeline_text)

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.after(10, self._reveal)

    def _center_on_screen(self) -> None:
        """Place the popup at the center of the screen / parent window."""
        if not self.winfo_exists():
            return
        self.update_idletasks()
        w = self.winfo_width() if self.winfo_width() > 1 else self.winfo_reqwidth()
        h = self.winfo_height() if self.winfo_height() > 1 else self.winfo_reqheight()
        parent = self.master
        try:
            if parent is not None:
                parent.update_idletasks()
                px = int(parent.winfo_rootx())
                py = int(parent.winfo_rooty())
                pw = int(parent.winfo_width())
                ph = int(parent.winfo_height())
                x = px + max(0, (pw - w) // 2)
                y = py + max(0, (ph - h) // 2)
            else:
                sw = int(self.winfo_screenwidth())
                sh = int(self.winfo_screenheight())
                x = max(0, (sw - w) // 2)
                y = max(0, (sh - h) // 2)
        except Exception:
            x, y = 80, 80
        try:
            self.wm_positionfrom("user")
        except Exception:
            pass
        self.geometry(f"+{x}+{y}")

    def _reveal(self):
        self._center_on_screen()
        self.deiconify()
        self.lift()
        self.focus_set()
        # Tiling WMs (notably Hyprland) often place type=dialog windows at the
        # cursor on map, ignoring pre-map geometry — re-assert after mapping.
        self.after_idle(self._center_on_screen)
        self.after(50, self._center_on_screen)

    def set_timeline(self, text: str):
        self.textbox.configure(state="normal")
        self.textbox.delete("1.0", "end")
        self.textbox.insert(
            "1.0",
            text
            or "Trajectory actions will be listed here chronologically once loaded.",
        )
        self.textbox.configure(state="disabled")

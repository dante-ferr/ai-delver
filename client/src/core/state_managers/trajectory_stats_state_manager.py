from typing import TYPE_CHECKING, Callable
import customtkinter as ctk
from .state_manager import StateManager

if TYPE_CHECKING:
    import customtkinter as ctk
    from src.app.components import LoadingLogsPanel


class TrajectoryStatsStateManager(StateManager):
    def __init__(self):
        super().__init__()
        self.disable_on_get_stats_elements: "set[ctk.CTkBaseClass]" = set()
        self.stats_logs_panel: "LoadingLogsPanel | None" = None
        self.on_refresh_stats_callbacks: list[Callable[[], None]] = []
        self.on_trajectory_added_callbacks: list[Callable[[], None]] = []
        self.on_stats_updated_callbacks: list[Callable[[], None]] = []
        self.victories_history: list = []
        self.steps_history: list = []

        self.add_variable("getting_stats", ctk.BooleanVar, False)
        self.add_callback("getting_stats", lambda _: self._update_ui_state())

    def add_on_refresh_stats_callback(self, callback: Callable[[], None]):
        self.on_refresh_stats_callbacks.append(callback)

    def remove_on_refresh_stats_callback(self, callback: Callable[[], None]):
        if callback in self.on_refresh_stats_callbacks:
            self.on_refresh_stats_callbacks.remove(callback)

    def refresh_stats(self):
        for callback in list(self.on_refresh_stats_callbacks):
            callback()

    def add_on_trajectory_added_callback(self, callback: Callable[[], None]):
        self.on_trajectory_added_callbacks.append(callback)

    def remove_on_trajectory_added_callback(self, callback: Callable[[], None]):
        if callback in self.on_trajectory_added_callbacks:
            self.on_trajectory_added_callbacks.remove(callback)

    def notify_trajectory_added(self):
        for callback in list(self.on_trajectory_added_callbacks):
            callback()

    def add_on_stats_updated_callback(self, callback: Callable[[], None]):
        self.on_stats_updated_callbacks.append(callback)

    def remove_on_stats_updated_callback(self, callback: Callable[[], None]):
        try:
            self.on_stats_updated_callbacks.remove(callback)
        except ValueError:
            pass

    def notify_stats_updated(self):
        for callback in list(self.on_stats_updated_callbacks):
            callback()

    def set_stats_logs_panel(self, panel: "LoadingLogsPanel"):
        self.stats_logs_panel = panel
        self._update_ui_state()

    def add_disable_on_get_stats_element(self, element: "ctk.CTkBaseClass"):
        self.disable_on_get_stats_elements.add(element)
        self._update_ui_state()

    def _update_ui_state(self):
        is_busy = self.get_value("getting_stats")

        state_for_disable_elements = "disabled" if is_busy else "normal"
        for element in self.disable_on_get_stats_elements:
            element.configure(state=state_for_disable_elements)

        if self.stats_logs_panel:
            if self.get_value("getting_stats"):
                self.stats_logs_panel.show_log("getting_stats", "Getting statistics...")
            else:
                self.stats_logs_panel.remove_log("getting_stats")

    def reset_states(self):
        self.set_value("getting_stats", False)

    @property
    def getting_stats(self):
        return self.get_value("getting_stats")

    @getting_stats.setter
    def getting_stats(self, value: bool):
        if self.get_value("getting_stats") == value:
            return
        self.set_value("getting_stats", value)


trajectory_stats_state_manager = TrajectoryStatsStateManager()

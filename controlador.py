import json
import os
import random
import sys
import threading
import time
import tkinter as tk
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from tkinter import messagebox, ttk

try:
    from pynput import keyboard
except ImportError:
    os.system(f"{sys.executable} -m pip install pynput")
    from pynput import keyboard


CONFIG_FILE = Path(__file__).with_name("r1_macro_config.json")
UI_REFRESH_MS = 500
MAX_RECENT_LOGS = 8


@dataclass
class MacroConfig:
    pre_action_delay_min: float = 0.02
    pre_action_delay_max: float = 0.09
    r_to_1_delay_min: float = 0.2
    r_to_1_delay_max: float = 0.4
    cycle_delay_seconds: float = 7.0
    cycle_delay_jitter_seconds: float = 0.35
    key_hold_min: float = 0.025
    key_hold_max: float = 0.075
    post_key_delay_min: float = 0.01
    post_key_delay_max: float = 0.05
    active_window_min_minutes: float = 10.0
    active_window_max_minutes: float = 11.0
    pause_window_min_seconds: float = 30.0
    pause_window_max_seconds: float = 40.0
    experience_per_combo: float = 137.5


FIELD_DEFS = [
    ("pre_action_delay_min", "Pre-acao min (s)"),
    ("pre_action_delay_max", "Pre-acao max (s)"),
    ("r_to_1_delay_min", "R -> 1 min (s)"),
    ("r_to_1_delay_max", "R -> 1 max (s)"),
    ("cycle_delay_seconds", "Delay do ciclo (s)"),
    ("cycle_delay_jitter_seconds", "Jitter do ciclo (+/-s)"),
    ("key_hold_min", "Tecla segurada min (s)"),
    ("key_hold_max", "Tecla segurada max (s)"),
    ("post_key_delay_min", "Pos-tecla min (s)"),
    ("post_key_delay_max", "Pos-tecla max (s)"),
    ("active_window_min_minutes", "Ativo min (min)"),
    ("active_window_max_minutes", "Ativo max (min)"),
    ("pause_window_min_seconds", "Pausa min (s)"),
    ("pause_window_max_seconds", "Pausa max (s)"),
    ("experience_per_combo", "Experiencia por combo"),
]

RANGE_FIELDS = [
    ("pre_action_delay_min", "pre_action_delay_max", "Pre-acao"),
    ("r_to_1_delay_min", "r_to_1_delay_max", "R -> 1"),
    ("key_hold_min", "key_hold_max", "Tecla segurada"),
    ("post_key_delay_min", "post_key_delay_max", "Pos-tecla"),
    ("active_window_min_minutes", "active_window_max_minutes", "Tempo ativo"),
    ("pause_window_min_seconds", "pause_window_max_seconds", "Pausa"),
]


key_ctrl = keyboard.Controller()
stop_event = threading.Event()
exit_event = threading.Event()
state_lock = threading.Lock()
config_lock = threading.Lock()

config = MacroConfig()
config_version = 0
worker_thread = None
running = False
paused = False
combo_count = 0
experiencia = 0.0
status_message = "Aguardando F1 para iniciar."
recent_logs = []


def log(message):
    global status_message

    line = f"[{time.strftime('%H:%M:%S')}] {message}"
    with state_lock:
        status_message = message
        recent_logs.append(line)
        del recent_logs[:-MAX_RECENT_LOGS]


def format_duration(seconds):
    total_seconds = int(round(seconds))
    minutes, seconds = divmod(total_seconds, 60)

    if minutes:
        return f"{minutes}m {seconds}s"
    return f"{seconds}s"


def format_number(value):
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.1f}"


def random_between(min_value, max_value):
    return random.uniform(min_value, max_value)


def get_config_snapshot():
    with config_lock:
        return replace(config), config_version


def set_config(new_config):
    global config, config_version

    with config_lock:
        if new_config == config:
            return config_version, False

        config = new_config
        config_version += 1
        return config_version, True


def wait_or_stop(seconds):
    return stop_event.wait(max(0, seconds))


def wait_random(min_value, max_value):
    return wait_or_stop(random_between(min_value, max_value))


def tap_key(char):
    cfg, _ = get_config_snapshot()
    if wait_random(cfg.pre_action_delay_min, cfg.pre_action_delay_max):
        return False

    cfg, _ = get_config_snapshot()
    key_ctrl.press(char)
    try:
        time.sleep(random_between(cfg.key_hold_min, cfg.key_hold_max))
    finally:
        key_ctrl.release(char)

    cfg, _ = get_config_snapshot()
    return not wait_random(cfg.post_key_delay_min, cfg.post_key_delay_max)


def cycle_delay(cfg):
    jitter = random.uniform(-cfg.cycle_delay_jitter_seconds, cfg.cycle_delay_jitter_seconds)
    return max(0.1, cfg.cycle_delay_seconds + jitter)


def record_combo():
    global combo_count, experiencia

    cfg, _ = get_config_snapshot()
    with state_lock:
        combo_count += 1
        experiencia += cfg.experience_per_combo


def schedule_active_period(cfg):
    min_seconds = cfg.active_window_min_minutes * 60
    max_seconds = cfg.active_window_max_minutes * 60
    active_seconds = random_between(min_seconds, max_seconds)
    return time.monotonic() + active_seconds, active_seconds


def take_scheduled_pause():
    global paused

    cfg, _ = get_config_snapshot()
    pause_seconds = random_between(cfg.pause_window_min_seconds, cfg.pause_window_max_seconds)

    with state_lock:
        paused = True
    log(f"Entrando em pausa por {format_duration(pause_seconds)}.")

    if wait_or_stop(pause_seconds):
        return None

    cfg, version = get_config_snapshot()
    next_pause_at, active_seconds = schedule_active_period(cfg)

    with state_lock:
        paused = False
    log(f"Retomando macro. Proxima pausa em {format_duration(active_seconds)}.")
    return next_pause_at, version


def wait_action_or_pause(seconds, pause_deadline):
    end_at = time.monotonic() + seconds

    while True:
        if stop_event.is_set():
            return "stop"

        now = time.monotonic()
        if now >= pause_deadline:
            return "pause"
        if now >= end_at:
            return "continue"

        wait_until = min(end_at, pause_deadline)
        if wait_or_stop(wait_until - now):
            return "stop"


def macro_loop():
    global paused, running

    cfg, seen_version = get_config_snapshot()
    next_pause_at, active_seconds = schedule_active_period(cfg)
    log("Macro iniciada. Pressione F2 para parar.")
    log(f"Proxima pausa em {format_duration(active_seconds)}.")

    try:
        while not stop_event.is_set():
            cfg, current_version = get_config_snapshot()
            if current_version != seen_version and not paused:
                seen_version = current_version
                next_pause_at, active_seconds = schedule_active_period(cfg)
                log(f"Configuracao aplicada. Proxima pausa em {format_duration(active_seconds)}.")

            if time.monotonic() >= next_pause_at:
                pause_result = take_scheduled_pause()
                if pause_result is None:
                    break
                next_pause_at, seen_version = pause_result
                continue

            if not tap_key("r"):
                break

            cfg, _ = get_config_snapshot()
            result = wait_action_or_pause(
                random_between(cfg.r_to_1_delay_min, cfg.r_to_1_delay_max),
                next_pause_at,
            )
            if result == "stop":
                break
            if result == "pause":
                pause_result = take_scheduled_pause()
                if pause_result is None:
                    break
                next_pause_at, seen_version = pause_result
                continue

            if not tap_key("1"):
                break

            record_combo()

            cfg, _ = get_config_snapshot()
            result = wait_action_or_pause(cycle_delay(cfg), next_pause_at)
            if result == "stop":
                break
            if result == "pause":
                pause_result = take_scheduled_pause()
                if pause_result is None:
                    break
                next_pause_at, seen_version = pause_result
    finally:
        with state_lock:
            running = False
            paused = False
        log("Macro parada. Pressione F1 para iniciar novamente.")


def start_macro():
    global combo_count, experiencia, paused, running, worker_thread

    with state_lock:
        if running:
            return False
        running = True
        paused = False
        combo_count = 0
        experiencia = 0.0
        recent_logs.clear()

    stop_event.clear()
    worker_thread = threading.Thread(target=macro_loop, daemon=True)
    worker_thread.start()
    return True


def stop_macro():
    stop_event.set()


def on_key_press(key):
    if key == keyboard.Key.f1:
        start_macro()
    elif key == keyboard.Key.f2:
        stop_macro()
    elif key == keyboard.Key.esc:
        stop_macro()
        exit_event.set()
        return False


def get_state_snapshot():
    with state_lock:
        if paused:
            status = "EM PAUSA"
        elif running:
            status = "RODANDO"
        else:
            status = "PARADO"

        return {
            "status": status,
            "combo_count": combo_count,
            "experiencia": experiencia,
            "status_message": status_message,
            "logs": list(recent_logs),
        }


class MacroApp:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("R + 1 Macro")
        self.root.geometry("760x640")
        self.root.minsize(680, 560)
        self.root.protocol("WM_DELETE_WINDOW", self.close)

        self.field_vars = {}
        self.validation_var = tk.StringVar(value="Configuracao pronta.")
        self.status_var = tk.StringVar(value="PARADO")
        self.combo_var = tk.StringVar(value="0")
        self.experience_var = tk.StringVar(value="0")
        self.message_var = tk.StringVar(value="Aguardando F1 para iniciar.")
        self.closed = False

        self._build_ui()
        self.load_config_from_memory()
        if CONFIG_FILE.exists():
            self.load_config_file()
        self.refresh()

    def _build_ui(self):
        root = self.root
        root.columnconfigure(0, weight=1)
        root.columnconfigure(1, weight=1)
        root.rowconfigure(1, weight=1)

        controls = ttk.LabelFrame(root, text="Configuracao")
        controls.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 8))

        metrics = ttk.LabelFrame(root, text="Metricas")
        metrics.grid(row=0, column=1, sticky="nsew", padx=12, pady=(12, 8))

        logs_frame = ttk.LabelFrame(root, text="Logs")
        logs_frame.grid(row=1, column=0, columnspan=2, sticky="nsew", padx=12, pady=(0, 12))
        logs_frame.rowconfigure(0, weight=1)
        logs_frame.columnconfigure(0, weight=1)

        for row, (attr, label) in enumerate(FIELD_DEFS):
            var = tk.StringVar()
            self.field_vars[attr] = var
            ttk.Label(controls, text=label).grid(row=row, column=0, sticky="w", padx=8, pady=3)
            entry = ttk.Entry(controls, textvariable=var, width=14)
            entry.grid(row=row, column=1, sticky="ew", padx=8, pady=3)
            entry.bind("<Return>", lambda _event: self.apply_config())
            entry.bind("<FocusOut>", lambda _event: self.apply_config(show_popup=False))

        controls.columnconfigure(1, weight=1)

        button_row = len(FIELD_DEFS)
        ttk.Button(controls, text="Aplicar", command=self.apply_config).grid(
            row=button_row, column=0, sticky="ew", padx=8, pady=(10, 3)
        )
        ttk.Button(controls, text="Salvar", command=self.save_config).grid(
            row=button_row, column=1, sticky="ew", padx=8, pady=(10, 3)
        )
        ttk.Button(controls, text="Carregar", command=self.load_config_file).grid(
            row=button_row + 1, column=0, columnspan=2, sticky="ew", padx=8, pady=3
        )

        ttk.Label(controls, textvariable=self.validation_var).grid(
            row=button_row + 2, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 3)
        )

        ttk.Label(metrics, text="Status").grid(row=0, column=0, sticky="w", padx=8, pady=5)
        ttk.Label(metrics, textvariable=self.status_var).grid(row=0, column=1, sticky="w", padx=8, pady=5)

        ttk.Label(metrics, text="Combos R+1").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Label(metrics, textvariable=self.combo_var).grid(row=1, column=1, sticky="w", padx=8, pady=5)

        ttk.Label(metrics, text="experiencia").grid(row=2, column=0, sticky="w", padx=8, pady=5)
        ttk.Label(metrics, textvariable=self.experience_var).grid(row=2, column=1, sticky="w", padx=8, pady=5)

        ttk.Label(metrics, text="Ultimo status").grid(row=3, column=0, sticky="w", padx=8, pady=5)
        ttk.Label(metrics, textvariable=self.message_var, wraplength=260).grid(
            row=3, column=1, sticky="w", padx=8, pady=5
        )

        ttk.Button(metrics, text="Iniciar", command=self.start_from_gui).grid(
            row=4, column=0, sticky="ew", padx=8, pady=(16, 5)
        )
        ttk.Button(metrics, text="Parar", command=stop_macro).grid(
            row=4, column=1, sticky="ew", padx=8, pady=(16, 5)
        )
        ttk.Label(metrics, text="Atalhos: F1 iniciar, F2 parar, ESC sair").grid(
            row=5, column=0, columnspan=2, sticky="w", padx=8, pady=(8, 5)
        )

        metrics.columnconfigure(1, weight=1)

        self.logs_text = tk.Text(logs_frame, height=10, wrap="word", state="disabled")
        self.logs_text.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)

        scrollbar = ttk.Scrollbar(logs_frame, command=self.logs_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 8), pady=8)
        self.logs_text.configure(yscrollcommand=scrollbar.set)

    def load_config_from_memory(self):
        cfg, _ = get_config_snapshot()
        for attr, _label in FIELD_DEFS:
            self.field_vars[attr].set(str(getattr(cfg, attr)))

    def collect_config(self):
        values = {}
        valid_names = {field.name for field in fields(MacroConfig)}

        for attr, label in FIELD_DEFS:
            raw_value = self.field_vars[attr].get().strip().replace(",", ".")
            try:
                value = float(raw_value)
            except ValueError as exc:
                raise ValueError(f"{label}: valor numerico invalido.") from exc

            if value < 0:
                raise ValueError(f"{label}: use valor maior ou igual a zero.")

            if attr in valid_names:
                values[attr] = value

        for min_attr, max_attr, label in RANGE_FIELDS:
            if values[min_attr] > values[max_attr]:
                raise ValueError(f"{label}: minimo nao pode ser maior que maximo.")

        return MacroConfig(**values)

    def apply_config(self, show_popup=True):
        try:
            new_config = self.collect_config()
        except ValueError as exc:
            self.validation_var.set(str(exc))
            if show_popup:
                messagebox.showerror("Configuracao invalida", str(exc))
            return False

        _version, changed = set_config(new_config)
        self.validation_var.set("Configuracao aplicada.")
        if changed:
            log("Configuracao atualizada pela interface.")
        return True

    def save_config(self):
        if not self.apply_config(show_popup=False):
            return

        cfg, _ = get_config_snapshot()
        CONFIG_FILE.write_text(json.dumps(asdict(cfg), indent=2), encoding="utf-8")
        self.validation_var.set(f"Configuracao salva em {CONFIG_FILE.name}.")
        log("Configuracao salva.")

    def load_config_file(self):
        if not CONFIG_FILE.exists():
            self.validation_var.set(f"{CONFIG_FILE.name} nao encontrado.")
            return

        try:
            data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            self.validation_var.set(f"Falha ao carregar configuracao: {exc}")
            return

        valid_names = {field.name for field in fields(MacroConfig)}
        for attr, value in data.items():
            if attr in valid_names and attr in self.field_vars:
                self.field_vars[attr].set(str(value))

        if self.apply_config(show_popup=False):
            self.validation_var.set(f"Configuracao carregada de {CONFIG_FILE.name}.")
            log("Configuracao carregada.")

    def start_from_gui(self):
        if not self.apply_config(show_popup=False):
            return

        self.root.focus_set()
        start_macro()

    def refresh(self):
        if exit_event.is_set():
            self.close()
            return

        state = get_state_snapshot()
        self.status_var.set(state["status"])
        self.combo_var.set(str(state["combo_count"]))
        self.experience_var.set(format_number(state["experiencia"]))
        self.message_var.set(state["status_message"])

        self.logs_text.configure(state="normal")
        self.logs_text.delete("1.0", tk.END)
        if state["logs"]:
            self.logs_text.insert(tk.END, "\n".join(state["logs"]))
        else:
            self.logs_text.insert(tk.END, "Nenhum log ainda.")
        self.logs_text.configure(state="disabled")

        self.root.after(UI_REFRESH_MS, self.refresh)

    def close(self):
        if self.closed:
            return

        self.closed = True
        stop_macro()
        exit_event.set()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    listener = keyboard.Listener(on_press=on_key_press)
    listener.start()

    app = MacroApp()
    try:
        app.run()
    finally:
        stop_macro()
        exit_event.set()
        listener.stop()


if __name__ == "__main__":
    main()

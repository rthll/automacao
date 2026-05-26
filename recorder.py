import time
import threading
import sys
import os
import random

try:
    from pynput import mouse, keyboard
    from pynput.mouse import Button, Controller as MouseController
    from pynput.keyboard import Key
except ImportError:
    os.system(f"{sys.executable} -m pip install pynput rich")
    from pynput import mouse, keyboard
    from pynput.mouse import Button, Controller as MouseController
    from pynput.keyboard import Key

try:
    from rich.console import Console, Group
    from rich.panel import Panel
    from rich.text import Text
    from rich.table import Table
    from rich.live import Live
    from rich.rule import Rule
    from rich import box
except ImportError:
    os.system(f"{sys.executable} -m pip install rich")
    from rich.console import Console, Group
    from rich.panel import Panel
    from rich.text import Text
    from rich.table import Table
    from rich.live import Live
    from rich.rule import Rule
    from rich import box

console = Console()

# ── Estado global ─────────────────────────────────────────────────────────────

class S:
    IDLE      = "idle"
    RECORDING = "recording"
    PLAYING   = "playing"

state        = S.IDLE
events       = []
repeat_count = 1
current_rep  = 0
status_msg   = "Aguardando comando."
lock         = threading.Lock()
mouse_ctrl   = MouseController()
stop_event   = threading.Event()

# Ajustes da humanizacao do mouse.
HUMANIZE_MOUSE = True
JITTER_PIXELS = 1
JITTER_INTERVAL = (0.35, 1.20)
MOVE_TARGET_JITTER_PIXELS = 1
CLICK_TARGET_JITTER_PIXELS = 1
CLICK_DURATION_JITTER_SECONDS = (0.10, 0.20)

def _random_offset(max_pixels):
    if max_pixels <= 0:
        return 0, 0

    dx = dy = 0
    while dx == 0 and dy == 0:
        dx = random.randint(-max_pixels, max_pixels)
        dy = random.randint(-max_pixels, max_pixels)
    return dx, dy

def _apply_mouse_jitter():
    if not HUMANIZE_MOUSE or JITTER_PIXELS <= 0:
        return

    try:
        x, y = mouse_ctrl.position
        dx, dy = _random_offset(JITTER_PIXELS)
        mouse_ctrl.position = (x + dx, y + dy)
    except Exception:
        pass

def _jittered_move_target(x, y):
    if not HUMANIZE_MOUSE or MOVE_TARGET_JITTER_PIXELS <= 0:
        return x, y

    dx, dy = _random_offset(MOVE_TARGET_JITTER_PIXELS)
    return x + dx, y + dy

def _jittered_click_target(x, y):
    if not HUMANIZE_MOUSE or CLICK_TARGET_JITTER_PIXELS <= 0:
        return x, y

    dx, dy = _random_offset(CLICK_TARGET_JITTER_PIXELS)
    return x + dx, y + dy

def _jittered_click_duration(duration, pressed):
    if not HUMANIZE_MOUSE or pressed:
        return duration

    jitter = random.uniform(*CLICK_DURATION_JITTER_SECONDS)
    if random.choice((True, False)):
        jitter *= -1
    return max(0.01, duration + jitter)

def _wait_with_jitter(duration):
    if duration <= 0:
        return

    slept = 0.0
    next_jitter = random.uniform(*JITTER_INTERVAL) if HUMANIZE_MOUSE else duration + 1

    while slept < duration:
        if stop_event.is_set():
            break
        chunk = min(0.05, duration - slept)
        time.sleep(chunk)
        slept += chunk

        if HUMANIZE_MOUSE and slept >= next_jitter and slept < duration:
            _apply_mouse_jitter()
            next_jitter += random.uniform(*JITTER_INTERVAL)

# ── Gravação ──────────────────────────────────────────────────────────────────

_last_evt_t     = None
_mouse_listener = None

def _record_move(x, y):
    global _last_evt_t
    t = time.perf_counter()
    dt = t - (_last_evt_t or t)
    _last_evt_t = t
    with lock:
        events.append((dt, "move", (x, y)))

def _record_click(x, y, button, pressed):
    global _last_evt_t
    t = time.perf_counter()
    dt = t - (_last_evt_t or t)
    _last_evt_t = t
    with lock:
        events.append((dt, "click", (x, y, button, pressed)))

def _record_scroll(x, y, dx, dy):
    global _last_evt_t
    t = time.perf_counter()
    dt = t - (_last_evt_t or t)
    _last_evt_t = t
    with lock:
        events.append((dt, "scroll", (x, y, dx, dy)))

def start_recording():
    global state, events, _last_evt_t, _mouse_listener, status_msg
    with lock:
        state  = S.RECORDING
        events = []
        status_msg = "Gravando... pressione F1 para parar."
    _last_evt_t = time.perf_counter()
    _mouse_listener = mouse.Listener(
        on_move=_record_move,
        on_click=_record_click,
        on_scroll=_record_scroll,
    )
    _mouse_listener.start()

def stop_recording():
    global state, _mouse_listener, status_msg
    if _mouse_listener:
        _mouse_listener.stop()
        _mouse_listener = None
    with lock:
        n = len(events)
        state = S.IDLE
        status_msg = f"Gravacao concluida — {n} eventos. Pressione F2 para reproduzir."

# ── Reprodução ────────────────────────────────────────────────────────────────

def _play_thread():
    global state, current_rep, status_msg
    stop_event.clear()
    for rep in range(repeat_count):
        if stop_event.is_set():
            break
        with lock:
            current_rep = rep + 1
            status_msg  = f"Reproduzindo... repetição {current_rep}/{repeat_count}"
        snap = list(events)
        for (dt, kind, data) in snap:
            if stop_event.is_set():
                break
            if kind == "click":
                dt = _jittered_click_duration(dt, data[3])
            if dt > 0:
                _wait_with_jitter(dt)
            if stop_event.is_set():
                break
            try:
                if kind == "move":
                    mouse_ctrl.position = _jittered_move_target(data[0], data[1])
                elif kind == "click":
                    x, y, button, pressed = data
                    mouse_ctrl.position = _jittered_click_target(x, y)
                    if pressed:
                        mouse_ctrl.press(button)
                    else:
                        mouse_ctrl.release(button)
                elif kind == "scroll":
                    x, y, dx, dy = data
                    mouse_ctrl.position = (x, y)
                    mouse_ctrl.scroll(dx, dy)
            except Exception:
                pass

    with lock:
        state = S.IDLE
        if stop_event.is_set():
            status_msg = "Reproducao interrompida. Pronto."
        else:
            status_msg = f"Reproducao concluida ({repeat_count}x). Pronto."

def start_playing():
    global state, status_msg
    if not events:
        with lock:
            status_msg = "Nenhuma gravacao disponivel. Pressione F1 para gravar."
        return
    with lock:
        state = S.PLAYING
    threading.Thread(target=_play_thread, daemon=True).start()

def stop_playing():
    stop_event.set()

# ── Hotkeys ───────────────────────────────────────────────────────────────────

def on_key_press(key):
    if key == Key.f1:
        if state == S.IDLE:
            start_recording()
        elif state == S.RECORDING:
            stop_recording()
    elif key == Key.f2:
        if state == S.IDLE:
            start_playing()
        elif state == S.PLAYING:
            stop_playing()
    elif key == Key.esc:
        stop_event.set()
        os._exit(0)

# ── UI ────────────────────────────────────────────────────────────────────────

COLOR = {S.IDLE: "white", S.RECORDING: "red", S.PLAYING: "green"}
BADGE = {S.IDLE: "  IDLE  ", S.RECORDING: "● REC   ", S.PLAYING: "▶ PLAY  "}

def build_ui():
    cur   = state
    color = COLOR[cur]

    # linha de status
    badge = Text(f" {BADGE[cur]} ", style=f"bold {color} on default")
    msg   = Text(f"  {status_msg}", style=color)
    status_line = Text.assemble(badge, msg)

    # tabela de info
    info = Table(box=None, show_header=False, padding=(0, 2), expand=False)
    info.add_column(style="dim", min_width=18)
    info.add_column(style="bold white")
    info.add_row("Repeticoes definidas", str(repeat_count))
    info.add_row("Eventos gravados",     str(len(events)))
    info.add_row("Humanizacao",          f"+/-{JITTER_PIXELS}px")
    rep_str = f"{current_rep}/{repeat_count}" if cur == S.PLAYING else "—"
    info.add_row("Repeticao atual",      rep_str)

    # tabela de atalhos
    keys = Table(box=None, show_header=False, padding=(0, 2), expand=False)
    keys.add_column(style="bold yellow", min_width=6)
    keys.add_column(style="dim")
    keys.add_row("F1",  "Iniciar / Parar gravacao")
    keys.add_row("F2",  "Iniciar / Parar reproducao")
    keys.add_row("ESC", "Sair")

    content = Group(
        Text(""),
        status_line,
        Text(""),
        Rule(style="dim"),
        Text(""),
        info,
        Text(""),
        Rule(style="dim"),
        Text(""),
        keys,
        Text(""),
    )

    return Panel(
        content,
        title="[bold]MOUSE MACRO RECORDER[/bold]",
        border_style=color,
        padding=(0, 2),
    )

# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    global repeat_count

    console.clear()
    console.print(Panel(
        "[bold]Mouse Macro Recorder[/bold]\n\n"
        "Grava e reproduz acoes do mouse automaticamente.\n\n"
        "[dim]F1[/dim] = Gravar   [dim]F2[/dim] = Reproduzir   [dim]ESC[/dim] = Sair",
        border_style="white",
        padding=(1, 3),
    ))

    console.print("\n[bold yellow]Quantas vezes repetir a macro?[/] (Enter = 1): ", end="")
    try:
        v = input().strip()
        repeat_count = max(1, int(v)) if v else 1
    except (ValueError, EOFError):
        repeat_count = 1

    console.clear()

    kbd = keyboard.Listener(on_press=on_key_press)
    kbd.start()

    try:
        with Live(build_ui(), refresh_per_second=8, console=console, screen=False) as live:
            while True:
                live.update(build_ui())
                time.sleep(0.12)
    except KeyboardInterrupt:
        pass

    stop_event.set()

if __name__ == "__main__":
    main()

import math
import os
import re
import shutil
import subprocess
import struct
import wave

from kivy.app import App
from kivy.core.audio import SoundLoader
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.utils import get_color_from_hex, platform

if platform not in ("android", "ios"):
    Window.size = (410, 760)

Window.clearcolor = get_color_from_hex("#0B1120")


def _write_click_wav(filepath: str, freq: float, dur_ms: int, decay: float) -> None:
    """Create a short, clean mechanical click WAV using Python stdlib."""
    rate = 22050
    n_samples = int(rate * (dur_ms / 1000.0))
    frames = bytearray()
    for i in range(n_samples):
        t = i / rate
        env = min(1.0, t / 0.001) * math.exp(-t * decay)
        val = (0.70 * math.sin(2.0 * math.pi * freq * t) + 0.30 * math.sin(2.0 * math.pi * 320.0 * t)) * env * 0.65
        sample = max(-32767, min(32767, int(val * 32767)))
        frames.extend(struct.pack("<h", sample))
    with wave.open(filepath, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        wf.writeframes(bytes(frames))


def _replace_paren_factorial(expr: str) -> str:
    """Convert '(... )!' into 'fact(...)' safely."""
    while ")!" in expr:
        idx = expr.find(")!")
        depth = 0
        start = -1
        for i in range(idx, -1, -1):
            if expr[i] == ")":
                depth += 1
            elif expr[i] == "(":
                depth -= 1
                if depth == 0:
                    start = i
                    break
        if start == -1:
            break
        inner = expr[start:idx + 1]
        expr = expr[:start] + f"fact{inner}" + expr[idx + 2:]
    return expr


def evaluate_expression(raw_expr: str, is_deg: bool, ans_val: float) -> float:
    s = raw_expr.strip()
    if not s:
        raise ValueError("Empty")

    s = (
        s.replace("×", "*")
        .replace("÷", "/")
        .replace("−", "-")
        .replace("^", "**")
        .replace("π", "pi")
        .replace("√(", "sqrt(")
        .replace("ANS", "ans")
    )

    open_p = s.count("(")
    close_p = s.count(")")
    if open_p > close_p:
        s += ")" * (open_p - close_p)

    s = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1*0.01)", s)
    s = s.replace(")%", ")*0.01")

    s = re.sub(r"(\d+(?:\.\d+)?)!", r"fact(\1)", s)
    s = _replace_paren_factorial(s)

    s = re.sub(
        r"(\d|\)|pi|ans|(?<![0-9.])e)\s*(?=\(|pi|ans|sqrt|cbrt|asin|acos|atan|sin|cos|tan|log|ln|abs|fact|(?<![0-9.])e(?![0-9+\-]))",
        r"\1*",
        s,
    )

    def _sin(x: float) -> float:
        return math.sin(math.radians(x) if is_deg else x)

    def _cos(x: float) -> float:
        return math.cos(math.radians(x) if is_deg else x)

    def _tan(x: float) -> float:
        r = math.radians(x) if is_deg else x
        if abs(math.cos(r)) < 1e-12:
            raise ValueError("Undefined tan")
        return math.tan(r)

    def _asin(x: float) -> float:
        val = math.asin(x)
        return math.degrees(val) if is_deg else val

    def _acos(x: float) -> float:
        val = math.acos(x)
        return math.degrees(val) if is_deg else val

    def _atan(x: float) -> float:
        val = math.atan(x)
        return math.degrees(val) if is_deg else val

    def _cbrt(x: float) -> float:
        return math.copysign(abs(x) ** (1.0 / 3.0), x)

    def _fact(x: float) -> int:
        if x < 0 or x > 170 or abs(x - round(x)) > 1e-9:
            raise ValueError("Invalid factorial")
        return math.factorial(int(round(x)))

    safe_env = {
        "sin": _sin,
        "cos": _cos,
        "tan": _tan,
        "asin": _asin,
        "acos": _acos,
        "atan": _atan,
        "sqrt": math.sqrt,
        "cbrt": _cbrt,
        "log": math.log10,
        "ln": math.log,
        "abs": abs,
        "fact": _fact,
        "pi": math.pi,
        "e": math.e,
        "ans": ans_val,
    }

    result = eval(s, {"__builtins__": {}}, safe_env)
    if isinstance(result, complex):
        raise ValueError("Complex result")
    val = float(result)
    if math.isnan(val) or math.isinf(val):
        raise ValueError("Math overflow")
    return val


def format_number(val: float) -> str:
    if abs(val) < 1e-12:
        return "0"
    formatted = f"{val:.11g}"
    if "e" not in formatted and "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    return formatted


class RoundedButton(Button):
    def __init__(self, bg_hex: str, radius: float = 12, **kwargs):
        super().__init__(**kwargs)
        self.background_normal = ""
        self.background_down = ""
        self.background_color = (0, 0, 0, 0)
        self.base_color = get_color_from_hex(bg_hex)
        self.down_color = [max(0.0, c * 0.72) for c in self.base_color[:3]] + [1.0]
        self.radius = dp(radius)

        with self.canvas.before:
            self._color_instr = Color(*self.base_color)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[self.radius])

        self.bind(pos=self._update_rect, size=self._update_rect, state=self._update_color)

    def set_bg(self, bg_hex: str) -> None:
        self.base_color = get_color_from_hex(bg_hex)
        self.down_color = [max(0.0, c * 0.72) for c in self.base_color[:3]] + [1.0]
        self._update_color()

    def _update_rect(self, *_args) -> None:
        self._rect.pos = self.pos
        self._rect.size = self.size

    def _update_color(self, *_args) -> None:
        self._color_instr.rgba = self.down_color if self.state == "down" else self.base_color


class SciCalcApp(App):
    def build(self):
        self.title = "SciCalc Pro"
        self.expr = ""
        self.is_deg = True
        self.sfx_enabled = True
        self.second_mode = False
        self.ans_val = 0.0
        self.mem_val = 0.0
        self.just_evaluated = False
        self.history: list[tuple[str, str]] = []
        self.history_modal: ModalView | None = None

        self._init_click_sounds()
        Window.bind(on_keyboard=self._on_android_key)

        root = BoxLayout(orientation="vertical", padding=dp(12), spacing=dp(8))

        # --- Top Bar: Title, Memory, SFX, DEG/RAD, History ---
        top_bar = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(6))
        title_lbl = Label(
            text="SciCalc",
            font_size=sp(18),
            bold=True,
            color=get_color_from_hex("#E2E8F0"),
            halign="left",
            valign="middle",
        )
        title_lbl.bind(size=title_lbl.setter("text_size"))
        top_bar.add_widget(title_lbl)

        self.mem_lbl = Label(
            text="",
            font_size=sp(12),
            color=get_color_from_hex("#FACC15"),
            size_hint_x=0.75,
        )
        top_bar.add_widget(self.mem_lbl)

        self.sfx_btn = RoundedButton(
            bg_hex="#0F766E", text="SFX", font_size=sp(13), bold=True, size_hint_x=0.62
        )
        self.sfx_btn.bind(on_release=self._toggle_sfx)
        top_bar.add_widget(self.sfx_btn)

        self.deg_btn = RoundedButton(
            bg_hex="#1D4ED8", text="DEG", font_size=sp(13), bold=True, size_hint_x=0.65
        )
        self.deg_btn.bind(on_release=self._toggle_deg)
        top_bar.add_widget(self.deg_btn)

        hist_btn = RoundedButton(
            bg_hex="#1E293B", text="History", font_size=sp(13), size_hint_x=0.80
        )
        hist_btn.bind(on_release=self._open_history)
        top_bar.add_widget(hist_btn)
        root.add_widget(top_bar)

        # --- Clean Display Card (no ScrollView / no white line!) ---
        disp_card = BoxLayout(
            orientation="vertical", size_hint_y=0.25, padding=[dp(16), dp(12)], spacing=dp(4)
        )
        with disp_card.canvas.before:
            Color(*get_color_from_hex("#111827"))
            self._disp_rect = RoundedRectangle(pos=disp_card.pos, size=disp_card.size, radius=[dp(16)])
        disp_card.bind(
            pos=lambda inst, v: setattr(self._disp_rect, "pos", v),
            size=lambda inst, v: setattr(self._disp_rect, "size", v),
        )

        # Primary display row: typed digits sit right here!
        self.expr_lbl = Label(
            text="0",
            font_size=sp(32),
            bold=True,
            color=get_color_from_hex("#F8FAFC"),
            size_hint_y=0.60,
            halign="right",
            valign="middle",
            shorten=True,
            shorten_from="left",
        )
        self.expr_lbl.bind(size=self.expr_lbl.setter("text_size"))
        disp_card.add_widget(self.expr_lbl)

        # Secondary preview / answer row underneath
        self.res_lbl = Label(
            text="",
            font_size=sp(22),
            bold=True,
            color=get_color_from_hex("#38BDF8"),
            size_hint_y=0.40,
            halign="right",
            valign="middle",
            shorten=True,
            shorten_from="right",
        )
        self.res_lbl.bind(size=self.res_lbl.setter("text_size"))
        disp_card.add_widget(self.res_lbl)
        root.add_widget(disp_card)

        # --- Scientific Keypad (5 columns x 4 rows) ---
        sci_grid = GridLayout(cols=5, spacing=dp(6), size_hint_y=0.31)
        self.shift_targets: dict[str, tuple[RoundedButton, str, str]] = {}

        sci_rows = [
            [("2nd", "shift"), ("MC", "mem"), ("MR", "mem"), ("M+", "mem"), ("M−", "mem")],
            [("sin", "trig1"), ("cos", "trig2"), ("tan", "trig3"), ("√", "root"), ("x²", "pow2")],
            [("ln", "ln"), ("log", "log"), ("x^y", "sci"), ("n!", "sci"), ("1/x", "sci")],
            [("(", "sci"), (")", "sci"), ("π", "sci"), ("e", "sci"), ("%", "sci")],
        ]
        shift_pairs = {
            "trig1": ("sin", "asin"),
            "trig2": ("cos", "acos"),
            "trig3": ("tan", "atan"),
            "root":  ("√",   "cbrt"),
            "pow2":  ("x²",  "x^3"),
            "ln":    ("ln",  "e^x"),
            "log":   ("log", "10^x"),
        }

        for row in sci_rows:
            for label_txt, role in row:
                color = "#1E293B" if role != "shift" else "#312E81"
                btn = RoundedButton(bg_hex=color, text=label_txt, font_size=sp(15), bold=(role == "shift"))
                btn.bind(on_release=lambda b, k=role: self._on_sci_press(b.text, k))
                if role in shift_pairs:
                    self.shift_targets[role] = (btn, shift_pairs[role][0], shift_pairs[role][1])
                elif role == "shift":
                    self.shift_btn = btn
                sci_grid.add_widget(btn)

        root.add_widget(sci_grid)

        # --- Main Keypad (4 columns x 5 rows, distinct bright Amber DEL!) ---
        main_grid = GridLayout(cols=4, spacing=dp(7), size_hint_y=0.44)
        main_keys = [
            ("AC", "#DC2626"),  ("DEL", "#D97706"), ("ANS", "#1E293B"), ("÷", "#2563EB"),
            ("7", "#334155"),   ("8", "#334155"),   ("9", "#334155"),   ("×", "#2563EB"),
            ("4", "#334155"),   ("5", "#334155"),   ("6", "#334155"),   ("−", "#2563EB"),
            ("1", "#334155"),   ("2", "#334155"),   ("3", "#334155"),   ("+", "#2563EB"),
            ("±", "#334155"),   ("0", "#334155"),   (".", "#334155"),   ("=", "#0EA5E9"),
        ]
        for txt, col in main_keys:
            fsize = sp(17) if txt in ("DEL", "ANS", "AC") else sp(21)
            btn = RoundedButton(bg_hex=col, text=txt, font_size=fsize, bold=True)
            btn.bind(on_release=lambda b: self._on_main_press(b.text))
            main_grid.add_widget(btn)

        root.add_widget(main_grid)
        return root

    def _init_click_sounds(self) -> None:
        self.tap_sounds = []
        self.tap_idx = 0
        self.eq_sound = None
        try:
            os.makedirs(self.user_data_dir, exist_ok=True)
            tap_path = os.path.join(self.user_data_dir, "tap.wav")
            eq_path = os.path.join(self.user_data_dir, "eq.wav")
            _write_click_wav(tap_path, freq=1150.0, dur_ms=20, decay=260.0)
            _write_click_wav(eq_path, freq=780.0, dur_ms=28, decay=190.0)
            for _ in range(3):
                s = SoundLoader.load(tap_path)
                if s:
                    s.volume = 0.55
                    self.tap_sounds.append(s)
            self.eq_sound = SoundLoader.load(eq_path)
            if self.eq_sound:
                self.eq_sound.volume = 0.65
        except Exception:
            pass

    def _init_click_sounds(self) -> None:
     self.tap_sounds = []
     self.tap_idx = 0
     self.eq_sound = None
     self.tap_path = ""
     self.eq_path = ""
     self._linux_player = None
     self._audio_procs: list[subprocess.Popen] = []

     try:
         os.makedirs(self.user_data_dir, exist_ok=True)
         self.tap_path = os.path.join(self.user_data_dir, "tap.wav")
         self.eq_path = os.path.join(self.user_data_dir, "eq.wav")
         _write_click_wav(self.tap_path, freq=1150.0, dur_ms=20, decay=260.0)
         _write_click_wav(self.eq_path, freq=780.0, dur_ms=28, decay=190.0)

         if platform in ("android", "ios"):
             for _ in range(3):
                 s = SoundLoader.load(self.tap_path)
                 if s:
                     s.volume = 0.55
                     self.tap_sounds.append(s)
             self.eq_sound = SoundLoader.load(self.eq_path)
             if self.eq_sound:
                 self.eq_sound.volume = 0.65
         else:
             self._linux_player = shutil.which("paplay") or shutil.which("aplay")
     except Exception:
         pass

    def _play_click(self, is_confirm: bool = False) -> None:
     if not self.sfx_enabled:
         return
     try:
         if platform in ("android", "ios"):
             if is_confirm and self.eq_sound:
                 self.eq_sound.stop()
                 self.eq_sound.play()
             elif self.tap_sounds:
                 s = self.tap_sounds[self.tap_idx]
                 self.tap_idx = (self.tap_idx + 1) % len(self.tap_sounds)
                 s.stop()
                 s.play()
         elif self._linux_player:
             self._audio_procs = [p for p in self._audio_procs if p.poll() is None]
             wav_p = self.eq_path if is_confirm else self.tap_path
             cmd = (
                 [self._linux_player, "-q", wav_p]
                 if os.path.basename(self._linux_player) == "aplay"
                 else [self._linux_player, wav_p]
             )
             self._audio_procs.append(
                 subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             )
     except Exception:
         pass

    def _on_android_key(self, _win, key: int, *_args) -> bool:
        if key == 27 and self.history_modal is not None:
            self.history_modal.dismiss()
            return True
        return False

    def _toggle_sfx(self, _btn) -> None:
        self.sfx_enabled = not self.sfx_enabled
        self.sfx_btn.text = "SFX" if self.sfx_enabled else "Mute"
        self.sfx_btn.set_bg("#0F766E" if self.sfx_enabled else "#475569")
        if self.sfx_enabled:
            self._play_click()

    def _toggle_deg(self, _btn) -> None:
        self._play_click()
        self.is_deg = not self.is_deg
        self.deg_btn.text = "DEG" if self.is_deg else "RAD"
        self.deg_btn.set_bg("#1D4ED8" if self.is_deg else "#0F766E")
        self._update_live_preview()

    def _toggle_shift(self) -> None:
        self.second_mode = not self.second_mode
        self.shift_btn.set_bg("#4F46E5" if self.second_mode else "#312E81")
        for _role, (btn, normal_lbl, alt_lbl) in self.shift_targets.items():
            btn.text = alt_lbl if self.second_mode else normal_lbl

    def _append(self, token: str, is_operator: bool = False) -> None:
        if self.just_evaluated:
            if is_operator:
                self.expr = "ANS"
            else:
                self.expr = ""
            self.just_evaluated = False
        self.expr += token
        self._refresh_display()

    def _on_sci_press(self, txt: str, role: str) -> None:
        self._play_click()
        if role == "shift":
            self._toggle_shift()
            return

        if txt in ("MC", "MR", "M+", "M−"):
            self._handle_memory(txt)
            return

        token_map = {
            "sin": "sin(",   "cos": "cos(",   "tan": "tan(",
            "asin": "asin(", "acos": "acos(", "atan": "atan(",
            "√": "√(",       "cbrt": "cbrt(",
            "x²": "^2",      "x^3": "^3",
            "ln": "ln(",     "e^x": "e^(",
            "log": "log(",   "10^x": "10^(",
            "x^y": "^",      "n!": "!",       "1/x": "^(-1)",
            "(": "(",        ")": ")",        "π": "π",
            "e": "e",        "%": "%",
        }
        tok = token_map.get(txt, txt)
        is_op = txt in ("x²", "x^3", "x^y", "n!", "1/x", "%")
        self._append(tok, is_operator=is_op)

        if self.second_mode:
            self._toggle_shift()

    def _on_main_press(self, txt: str) -> None:
        self._play_click(is_confirm=(txt in ("=", "AC", "DEL")))

        if txt == "AC":
            self.expr = ""
            self.just_evaluated = False
            self.expr_lbl.text = "0"
            self.expr_lbl.font_size = sp(32)
            self.expr_lbl.color = get_color_from_hex("#F8FAFC")
            self.res_lbl.text = ""
            return

        if txt == "DEL":
            if self.just_evaluated:
                self.expr = ""
                self.just_evaluated = False
            else:
                for fn in ("asin(", "acos(", "atan(", "sqrt(", "cbrt(", "sin(", "cos(", "tan(", "log(", "ln(", "ANS", "√("):
                    if self.expr.endswith(fn):
                        self.expr = self.expr[:-len(fn)]
                        self._refresh_display()
                        return
                self.expr = self.expr[:-1]
            self._refresh_display()
            return

        if txt == "±":
            if self.just_evaluated:
                self.expr = f"-({self.expr})" if not self.expr.startswith("-") else self.expr[1:]
                self.just_evaluated = False
            elif self.expr.startswith("-(") and self.expr.endswith(")"):
                self.expr = self.expr[2:-1]
            elif self.expr:
                self.expr = f"-({self.expr})"
            self._refresh_display()
            return

        if txt == "=":
            if not self.expr:
                return
            try:
                val = evaluate_expression(self.expr, self.is_deg, self.ans_val)
                res_str = format_number(val)
                self.history.insert(0, (self.expr, res_str))
                self.history = self.history[:8]
                self.ans_val = val
                self.expr_lbl.text = res_str
                self.expr_lbl.font_size = sp(34)
                self.expr_lbl.color = get_color_from_hex("#38BDF8")
                self.res_lbl.text = self.expr + " ="
                self.res_lbl.font_size = sp(18)
                self.res_lbl.color = get_color_from_hex("#94A3B8")
                self.expr = res_str
                self.just_evaluated = True
            except Exception:
                self.res_lbl.text = "Math Error"
                self.res_lbl.font_size = sp(20)
                self.res_lbl.color = get_color_from_hex("#F87171")
            return

        is_op = txt in ("÷", "×", "−", "+")
        self._append(txt, is_operator=is_op)

    def _handle_memory(self, key: str) -> None:
        if key == "MC":
            self.mem_val = 0.0
        elif key == "MR":
            self._append(format_number(self.mem_val), is_operator=False)
        else:
            try:
                cur = evaluate_expression(self.expr, self.is_deg, self.ans_val) if self.expr else self.ans_val
                if key == "M+":
                    self.mem_val += cur
                elif key == "M−":
                    self.mem_val -= cur
            except Exception:
                return
        self.mem_lbl.text = f"M: {format_number(self.mem_val)}" if abs(self.mem_val) >= 1e-12 else ""

    def _refresh_display(self) -> None:
        txt = self.expr if self.expr else "0"
        self.expr_lbl.text = txt
        self.expr_lbl.color = get_color_from_hex("#F8FAFC")
        # Auto-scale font cleanly so long expressions remain readable
        if len(txt) <= 13:
            self.expr_lbl.font_size = sp(32)
        elif len(txt) <= 20:
            self.expr_lbl.font_size = sp(25)
        else:
            self.expr_lbl.font_size = sp(20)
        self._update_live_preview()

    def _update_live_preview(self) -> None:
        if not self.expr or self.just_evaluated:
            return
        try:
            val = evaluate_expression(self.expr, self.is_deg, self.ans_val)
            res_str = format_number(val)
            self.res_lbl.font_size = sp(22)
            self.res_lbl.color = get_color_from_hex("#38BDF8")
            self.res_lbl.text = ("= " + res_str) if res_str != self.expr else ""
        except Exception:
            self.res_lbl.text = ""

    def _open_history(self, _btn) -> None:
        self._play_click()
        modal = ModalView(size_hint=(0.9, 0.72), background_color=(0, 0, 0, 0.7))
        self.history_modal = modal

        box = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(10))
        with box.canvas.before:
            Color(*get_color_from_hex("#0F172A"))
            rect = RoundedRectangle(pos=box.pos, size=box.size, radius=[dp(16)])
        box.bind(
            pos=lambda inst, v: setattr(rect, "pos", v),
            size=lambda inst, v: setattr(rect, "size", v),
        )

        hdr = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(8))
        hdr.add_widget(Label(text="Recent Calculations (Tap to Reuse)", font_size=sp(14), bold=True))
        close_b = RoundedButton(bg_hex="#DC2626", text="Close", font_size=sp(14), size_hint_x=0.35)
        close_b.bind(on_release=lambda *_: modal.dismiss())
        hdr.add_widget(close_b)
        box.add_widget(hdr)

        list_box = BoxLayout(orientation="vertical", spacing=dp(8))
        if not self.history:
            list_box.add_widget(Label(text="No history yet.", color=get_color_from_hex("#94A3B8")))
        else:
            for expr_item, res_item in self.history:
                item_btn = RoundedButton(
                    bg_hex="#1E293B",
                    text=f"{expr_item}  =  {res_item}",
                    font_size=sp(15),
                    size_hint_y=None,
                    height=dp(46),
                )
                item_btn.bind(on_release=lambda _b, r=res_item: self._reuse_history(r, modal))
                list_box.add_widget(item_btn)
            list_box.add_widget(BoxLayout())

        box.add_widget(list_box)
        modal.add_widget(box)
        modal.open()

    def _reuse_history(self, res_str: str, modal: ModalView) -> None:
        self._play_click()
        modal.dismiss()
        self._append(res_str, is_operator=False)


if __name__ == "__main__":
    SciCalcApp().run()

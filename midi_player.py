import sys
import time
import subprocess
import importlib.util


def check_deps():
    if getattr(sys, "frozen", False):
        return
    req = {"PyQt6": "PyQt6", "mido": "mido", "rtmidi": "python-rtmidi"}
    miss = [v for k, v in req.items() if importlib.util.find_spec(k) is None]
    if miss:
        subprocess.check_call([sys.executable, "-m", "pip", "install", *miss])


check_deps()

import mido
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QPushButton, QComboBox, QLabel, QFileDialog, QSpinBox, QSlider
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QPainter, QPen, QColor, QFont


class MidiSignals(QObject):
    live_note = pyqtSignal(int, bool)


class ScoreWidget(QWidget):
    SHARPS = [(0, ""), (0, "\u266f"), (1, ""), (1, "\u266f"), (2, ""), (3, ""),
              (3, "\u266f"), (4, ""), (4, "\u266f"), (5, ""), (5, "\u266f"), (6, "")]
    FLATS = [(0, ""), (1, "\u266d"), (1, ""), (2, "\u266d"), (2, ""), (3, ""),
             (4, "\u266d"), (4, ""), (5, "\u266d"), (5, ""), (6, "\u266d"), (6, "")]

    def __init__(self, slider):
        super().__init__()
        self.setMinimumHeight(340)
        self.slider = slider
        self.use_flats = False
        self.pps = 180.0
        self.notes = []
        self.rests = []
        self.bars = []
        self.total_dur = 10.0
        self.cur_time = 0.0
        self.live_notes = set()

    def load_channel_notes(self, mid, ch):
        self.notes.clear()
        self.rests.clear()
        self.bars.clear()
        if not mid:
            self.update()
            return
        t = 0.0
        tempo = 500000
        num, den = 4, 4
        active = {}
        changes = [(0.0, tempo, num, den)]

        for msg in mid:
            t += msg.time
            if msg.type == "set_tempo":
                tempo = msg.tempo
                changes.append((t, tempo, num, den))
            elif msg.type == "time_signature":
                num, den = msg.numerator, msg.denominator
                changes.append((t, tempo, num, den))
            if getattr(msg, "channel", -1) != ch:
                continue
            if msg.type == "note_on" and msg.velocity > 0:
                active.setdefault(msg.note, []).append((t, tempo))
            elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                if active.get(msg.note):
                    st, st_tempo = active[msg.note].pop(0)
                    dur_sec = max(0.05, t - st)
                    beats = dur_sec / (st_tempo / 1_000_000.0)
                    self.notes.append({"n": msg.note, "s": st, "e": st + dur_sec, "b": beats})

        for n, starts in active.items():
            for st, st_tempo in starts:
                beats = max(0.25, (t - st) / (st_tempo / 1_000_000.0))
                self.notes.append({"n": n, "s": st, "e": max(t, st + 0.1), "b": beats})

        self.notes.sort(key=lambda x: x["s"])
        self.total_dur = max(t, 1.0)

        # Calcolo pause negli intervalli di silenzio
        last_end = 0.0
        c_idx = 0
        for ev in self.notes:
            if ev["s"] > last_end + 0.05:
                while c_idx + 1 < len(changes) and changes[c_idx + 1][0] <= last_end + 0.001:
                    c_idx += 1
                beat_sec = changes[c_idx][1] / 1_000_000.0
                gap_beats = (ev["s"] - last_end) / beat_sec
                cur_t = last_end
                rem = gap_beats
                for r_beats, r_type in [(4.0, "whole"), (2.0, "half"), (1.0, "quarter"), (0.5, "eighth"), (0.25, "16th")]:
                    while rem >= r_beats * 0.85:
                        self.rests.append({"s": cur_t, "type": r_type})
                        cur_t += r_beats * beat_sec
                        rem -= r_beats
            if ev["e"] > last_end:
                last_end = ev["e"]

        cur_b, bar_idx, c_idx = 0.0, 1, 0
        while cur_b <= self.total_dur + 1.0:
            while c_idx + 1 < len(changes) and changes[c_idx + 1][0] <= cur_b + 0.001:
                c_idx += 1
            _, c_tempo, c_num, c_den = changes[c_idx]
            bar_dur = (c_tempo / 1_000_000.0) * c_num * (4.0 / c_den)
            self.bars.append((cur_b, bar_idx))
            cur_b += max(0.1, bar_dur)
            bar_idx += 1

        self.cur_time = 0.0
        self.slider.setMaximum(int(self.total_dur * 100))
        self.slider.setValue(0)
        self.update()
    def set_time(self, t):
        self.cur_time = t
        self.slider.blockSignals(True)
        self.slider.setValue(int(t * 100))
        self.slider.blockSignals(False)
        self.update()

    def set_live(self, note, is_on):
        if is_on:
            self.live_notes.add(note)
        else:
            self.live_notes.discard(note)
        self.update()

    def classify_beats(self, b):
        if b >= 3.5:
            return False, False, 0, False
        if b >= 2.6:
            return False, True, 0, True
        if b >= 1.75:
            return False, True, 0, False
        if b >= 1.35:
            return True, True, 0, True
        if b >= 0.85:
            return True, True, 0, False
        if b >= 0.65:
            return True, True, 1, True
        if b >= 0.42:
            return True, True, 1, False
        return True, True, 2, False

    def draw_rest(self, p, x, r_type, bot_y, sp):
        p.setBrush(QColor("#222222"))
        p.setPen(QPen(QColor("#222222"), 1.5))
        if r_type == "whole":
            # Appesa sotto la 4a riga dal basso (bot_y - 3 * sp)
            p.drawRect(int(x), int(bot_y - 3 * sp), 12, int(sp * 0.45))
        elif r_type == "half":
            # Appoggiata sopra la 3a riga dal basso (bot_y - 2 * sp)
            p.drawRect(int(x), int(bot_y - 2 * sp - sp * 0.45), 12, int(sp * 0.45))
        else:
            symbols = {"quarter": "\U0001d13d", "eighth": "\U0001d13e", "16th": "\U0001d13f"}
            p.setFont(QFont("Segoe UI Symbol", 24))
            p.drawText(int(x), int(bot_y - sp * 0.8), symbols[r_type])

    def draw_note(self, p, x, note, treble_bot_y, bass_bot_y, sp, color, beats=1.0):
        deg, acc = (self.FLATS if self.use_flats else self.SHARPS)[note % 12]
        abs_step = ((note // 12) - 1) * 7 + deg
        if note >= 60:
            bot_y, steps = treble_bot_y, abs_step - 30
        else:
            bot_y, steps = bass_bot_y, abs_step - 18

        y = bot_y - (steps * (sp / 2.0))
        filled, has_stem, flags, dotted = self.classify_beats(beats)

        p.setPen(QPen(QColor("#333333"), 1.3))
        if steps <= -2:
            for s in range(-2, steps - 1, -2):
                ly = bot_y - (s * (sp / 2.0))
                p.drawLine(int(x - 5), int(ly), int(x + 19), int(ly))
        elif steps >= 10:
            for s in range(10, steps + 1, 2):
                ly = bot_y - (s * (sp / 2.0))
                p.drawLine(int(x - 5), int(ly), int(x + 19), int(ly))

        if acc:
            p.setPen(QPen(color, 1.5))
            p.setFont(QFont("Segoe UI Symbol", 13, QFont.Weight.Bold))
            p.drawText(int(x - 14), int(y + 5), acc)

        p.setPen(QPen(color, 2.0))
        p.setBrush(color if filled else QColor("#FAFAFA"))
        head_w = 15 if not has_stem else 13
        p.drawEllipse(int(x), int(y - sp / 2 + 2), head_w, 10)

        if dotted:
            p.setBrush(color)
            p.drawEllipse(int(x + head_w + 4), int(y - 2), 4, 4)

        if has_stem:
            stem_up = steps < 4
            sx = int(x + 12) if stem_up else int(x + 1)
            sy_end = int(y - 34) if stem_up else int(y + 34)
            p.setPen(QPen(color, 1.8))
            p.drawLine(sx, int(y), sx, sy_end)
            for f in range(flags):
                fy = sy_end + (f * 7 if stem_up else -f * 7)
                cy = fy + (12 if stem_up else -12)
                p.drawLine(sx, fy, sx + 9, cy)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#FAFAFA"))
        w, h, sp = self.width(), self.height(), 13
        mid_y = h / 2.0
        treble_bot_y, treble_top_y = mid_y - 24, mid_y - 24 - 4 * sp
        bass_top_y, bass_bot_y = mid_y + 24, mid_y + 24 + 4 * sp

        p.setPen(QPen(QColor("#333333"), 1.5))
        for i in range(5):
            p.drawLine(35, int(treble_bot_y - i * sp), w - 20, int(treble_bot_y - i * sp))
            p.drawLine(35, int(bass_bot_y - i * sp), w - 20, int(bass_bot_y - i * sp))
        p.setPen(QPen(QColor("#222222"), 2.2))
        p.drawLine(35, int(treble_top_y), 35, int(bass_bot_y))

        p.setFont(QFont("Segoe UI Symbol", 40))
        p.drawText(40, int(treble_bot_y + 8), "\U0001d11e")
        p.setFont(QFont("Segoe UI Symbol", 34))
        p.drawText(42, int(bass_top_y + 36), "\U0001d122")

        playhead_x = 150
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        for bar_t, bar_num in self.bars:
            bx = playhead_x + (bar_t - self.cur_time) * self.pps - 8
            if bx < 95:
                continue
            if bx > w:
                break
            p.setPen(QPen(QColor("#555555"), 1.5))
            p.drawLine(int(bx), int(treble_top_y), int(bx), int(bass_bot_y))
            p.setPen(QPen(QColor("#444444"), 1.0))
            p.drawText(int(bx + 3), int(treble_top_y - 8), str(bar_num))

        # Pause sul pentagramma superiore
        for r in self.rests:
            rx = playhead_x + (r["s"] - self.cur_time) * self.pps
            if rx < 95:
                continue
            if rx > w:
                break
            self.draw_rest(p, rx, r["type"], treble_bot_y, sp)

        p.setPen(QPen(QColor("#E53935"), 1.8, Qt.PenStyle.DashLine))
        p.drawLine(playhead_x, int(treble_top_y - 12), playhead_x, int(bass_bot_y + 12))

        for ev in self.notes:
            x = playhead_x + (ev["s"] - self.cur_time) * self.pps
            if x < 95:
                continue
            if x > w:
                break
            active = ev["s"] <= self.cur_time <= ev["e"]
            col = QColor("#D32F2F") if active else QColor("#000000")
            self.draw_note(p, x, ev["n"], treble_bot_y, bass_bot_y, sp, col, ev["b"])

        for n in sorted(self.live_notes):
            self.draw_note(p, playhead_x - 6, n, treble_bot_y, bass_bot_y, sp, QColor("#2E7D32"), 1.0)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            factor = 1.15 if e.angleDelta().y() > 0 else 0.85
            self.pps = max(60.0, min(450.0, self.pps * factor))
            self.update()
        else:
            step = -0.5 if e.angleDelta().y() > 0 else 0.5
            self.set_time(max(0.0, min(self.total_dur, self.cur_time + step)))


class MidiPlayerWindow(QMainWindow):
    GM_INSTRUMENTS = [
        "Acoustic Grand Piano", "Bright Acoustic Piano", "Electric Grand Piano", "Honky-tonk Piano",
        "Electric Piano 1", "Electric Piano 2", "Harpsichord", "Clavinet",
        "Celesta", "Glockenspiel", "Music Box", "Vibraphone",
        "Marimba", "Xylophone", "Tubular Bells", "Dulcimer",
        "Drawbar Organ", "Percussive Organ", "Rock Organ", "Church Organ",
        "Reed Organ", "Accordion", "Harmonica", "Tango Accordion",
        "Acoustic Guitar (nylon)", "Acoustic Guitar (steel)", "Electric Guitar (jazz)", "Electric Guitar (clean)",
        "Electric Guitar (muted)", "Overdriven Guitar", "Distortion Guitar", "Guitar Harmonics",
        "Acoustic Bass", "Electric Bass (finger)", "Electric Bass (pick)", "Fretless Bass",
        "Slap Bass 1", "Slap Bass 2", "Synth Bass 1", "Synth Bass 2",
        "Violin", "Viola", "Cello", "Contrabass",
        "Tremolo Strings", "Pizzicato Strings", "Orchestral Harp", "Timpani",
        "String Ensemble 1", "String Ensemble 2", "Synth Strings 1", "Synth Strings 2",
        "Choir Aahs", "Voice Oohs", "Synth Voice", "Orchestra Hit",
        "Trumpet", "Trombone", "Tuba", "Muted Trumpet",
        "French Horn", "Brass Section", "Synth Brass 1", "Synth Brass 2",
        "Soprano Sax", "Alto Sax", "Tenor Sax", "Baritone Sax",
        "Oboe", "English Horn", "Bassoon", "Clarinet",
        "Piccolo", "Flute", "Recorder", "Pan Flute",
        "Blown Bottle", "Shakuhachi", "Whistle", "Ocarina",
        "Lead 1 (square)", "Lead 2 (sawtooth)", "Lead 3 (calliope)", "Lead 4 (chiff)",
        "Lead 5 (charang)", "Lead 6 (voice)", "Lead 7 (fifths)", "Lead 8 (bass + lead)",
        "Pad 1 (new age)", "Pad 2 (warm)", "Pad 3 (polysynth)", "Pad 4 (choir)",
        "Pad 5 (bowed)", "Pad 6 (metallic)", "Pad 7 (halo)", "Pad 8 (sweep)",
        "FX 1 (rain)", "FX 2 (soundtrack)", "FX 3 (crystal)", "FX 4 (atmosphere)",
        "FX 5 (brightness)", "FX 6 (goblins)", "FX 7 (echoes)", "FX 8 (sci-fi)",
        "Sitar", "Banjo", "Shamisen", "Koto",
        "Kalimba", "Bagpipe", "Fiddle", "Shanai",
        "Tinkle Bell", "Agogo", "Steel Drums", "Woodblock",
        "Taiko Drum", "Melodic Tom", "Synth Drum", "Reverse Cymbal",
        "Guitar Fret Noise", "Breath Noise", "Seashore", "Bird Tweet",
        "Telephone Ring", "Helicopter", "Applause", "Gunshot"
    ]

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Windows x64 MIDI Player & Live Score")
        self.resize(980, 560)
        self.mid = None
        self.events = []
        self.ev_idx = 0
        self.playing = False
        self.mute_selected = False
        self.out_p = None
        self.in_p = None
        self.start_wall = 0.0
        self.offset_t = 0.0
        self.sig = MidiSignals()
        self.sig.live_note.connect(lambda n, o: self.score.set_live(n, o))
        self.play_timer = QTimer(self)
        self.play_timer.setInterval(5)
        self.play_timer.timeout.connect(self.tick)

        c = QWidget()
        self.setCentralWidget(c)
        lay = QVBoxLayout(c)

        r1 = QHBoxLayout()
        r1.addWidget(QLabel("MIDI In:"))
        self.in_cb = QComboBox()
        self.in_cb.currentTextChanged.connect(self.set_in)
        r1.addWidget(self.in_cb, 1)
        r1.addWidget(QLabel("MIDI Out:"))
        self.out_cb = QComboBox()
        self.out_cb.currentTextChanged.connect(self.set_out)
        r1.addWidget(self.out_cb, 1)
        b_ref = QPushButton("Aggiorna")
        b_ref.clicked.connect(self.refresh_ports)
        r1.addWidget(b_ref)
        lay.addLayout(r1)

        r2 = QHBoxLayout()
        b_ld = QPushButton("Carica MIDI...")
        b_ld.clicked.connect(self.load_mid)
        r2.addWidget(b_ld)
        self.b_pl = QPushButton("Play")
        self.b_pl.clicked.connect(self.play)
        self.b_pl.setEnabled(False)
        r2.addWidget(self.b_pl)
        self.b_st = QPushButton("Stop")
        self.b_st.clicked.connect(self.stop)
        self.b_st.setEnabled(False)
        r2.addWidget(self.b_st)
        r2.addWidget(QLabel("Canale:"))
        self.spn = QSpinBox()
        self.spn.setRange(1, 16)
        self.spn.valueChanged.connect(self.on_ch_change)
        r2.addWidget(self.spn)
        self.b_mute = QPushButton("Mute Canale")
        self.b_mute.setCheckable(True)
        self.b_mute.toggled.connect(self.on_mute_toggle)
        r2.addWidget(self.b_mute)
        acc = QComboBox()
        acc.addItems(["Diesis (\u266f)", "Bemolle (\u266d)"])
        acc.currentIndexChanged.connect(self.on_acc_change)
        r2.addWidget(acc)
        lay.addLayout(r2)

        self.lbl = QLabel("Carica un file MIDI per vedere subito lo spartito.")
        lay.addWidget(self.lbl)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.valueChanged.connect(self.on_seek)
        self.score = ScoreWidget(self.slider)
        lay.addWidget(self.score)
        lay.addWidget(self.slider)
        self.refresh_ports()
    def get_channel_instrument(self, ch):
        if not self.mid:
            return "Nessun file"
        if ch == 9:
            return "Batteria / Percussioni (Standard Kit)"
        for _, msg in self.events:
            if msg.type == "program_change" and msg.channel == ch:
                prog = msg.program
                if 0 <= prog < len(self.GM_INSTRUMENTS):
                    return f"{self.GM_INSTRUMENTS[prog]} (PC {prog + 1})"
        return "Acoustic Grand Piano (Default)"

    def send_midi_reset(self):
        if not self.out_p:
            return
        resets = [
            (0x7E, 0x7F, 0x09, 0x01),
            (0x41, 0x10, 0x42, 0x12, 0x40, 0x00, 0x7F, 0x00, 0x41),
            (0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00),
        ]
        for data in resets:
            try:
                self.out_p.send(mido.Message("sysex", data=data))
                time.sleep(0.05)
            except Exception:
                pass
        for c in range(16):
            try:
                self.out_p.send(mido.Message("control_change", channel=c, control=121, value=0))
            except Exception:
                pass

    def silence_channel(self, ch):
        if self.out_p:
            try:
                self.out_p.send(mido.Message("control_change", channel=ch, control=123, value=0))
            except Exception:
                pass

    def on_mute_toggle(self, checked):
        self.mute_selected = checked
        if checked:
            self.b_mute.setStyleSheet("background-color: #D32F2F; color: white; font-weight: bold;")
            self.silence_channel(self.spn.value() - 1)
        else:
            self.b_mute.setStyleSheet("")

    def on_acc_change(self, idx):
        self.score.use_flats = (idx == 1)
        self.score.update()

    def refresh_ports(self):
        self.in_cb.blockSignals(True)
        self.out_cb.blockSignals(True)
        self.in_cb.clear()
        self.out_cb.clear()
        self.in_cb.addItem("Nessuno")
        self.in_cb.addItems(mido.get_input_names())
        outs = mido.get_output_names()
        self.out_cb.addItems(outs)
        self.in_cb.blockSignals(False)
        self.out_cb.blockSignals(False)
        if outs:
            self.set_out(outs[0])

    def set_out(self, name):
        if self.out_p:
            self.out_p.close()
            self.out_p = None
        if name:
            try:
                self.out_p = mido.open_output(name)
            except Exception as e:
                self.lbl.setText(f"Errore MIDI Out: {e}")

    def set_in(self, name):
        if self.in_p:
            self.in_p.close()
            self.in_p = None
        if name and name != "Nessuno":
            try:
                self.in_p = mido.open_input(name, callback=self.on_in)
            except Exception as e:
                self.lbl.setText(f"Errore MIDI In: {e}")

    def on_in(self, msg):
        if self.out_p and not msg.is_meta and msg.type != "sysex":
            try:
                self.out_p.send(msg)
            except Exception:
                pass
        if msg.type in ("note_on", "note_off"):
            is_on = (msg.type == "note_on" and msg.velocity > 0)
            self.sig.live_note.emit(msg.note, is_on)

    def on_ch_change(self, val):
        if self.mute_selected:
            self.silence_channel(val - 1)
        self.score.load_channel_notes(self.mid, val - 1)
        if self.mid:
            inst = self.get_channel_instrument(val - 1)
            self.lbl.setText(f"Canale {val} [{inst}]: {len(self.score.notes)} note.")

    def on_seek(self, val):
        if not self.playing:
            self.score.set_time(val / 100.0)

    def load_mid(self):
        p, _ = QFileDialog.getOpenFileName(self, "Apri MIDI", "", "MIDI (*.mid *.midi)")
        if p:
            self.stop()
            self.send_midi_reset()
            self.mid = mido.MidiFile(p)
            self.events = []
            t = 0.0
            for m in self.mid:
                t += m.time
                if not m.is_meta and m.type != "sysex":
                    self.events.append((t, m))
            ch = self.spn.value() - 1
            self.score.load_channel_notes(self.mid, ch)
            inst = self.get_channel_instrument(ch)
            self.lbl.setText(f"Caricato: {p} | Canale {ch + 1} [{inst}]: {len(self.score.notes)} note.")
            self.b_pl.setEnabled(True)

    def play(self):
        if not self.mid or self.playing:
            return
        self.offset_t = self.score.cur_time
        self.ev_idx = 0
        while self.ev_idx < len(self.events) and self.events[self.ev_idx][0] < self.offset_t:
            self.ev_idx += 1
        self.start_wall = time.time()
        self.playing = True
        self.b_pl.setEnabled(False)
        self.b_st.setEnabled(True)
        self.play_timer.start()

    def stop(self):
        self.playing = False
        self.play_timer.stop()
        self.b_pl.setEnabled(self.mid is not None)
        self.b_st.setEnabled(False)
        for c in range(16):
            self.silence_channel(c)

    def tick(self):
        if not self.playing:
            return
        now_t = self.offset_t + (time.time() - self.start_wall)
        sel_ch = self.spn.value() - 1
        while self.ev_idx < len(self.events) and self.events[self.ev_idx][0] <= now_t:
            _, msg = self.events[self.ev_idx]
            if self.out_p:
                is_muted_note = (
                    self.mute_selected
                    and getattr(msg, "channel", -1) == sel_ch
                    and msg.type in ("note_on", "note_off")
                )
                if not is_muted_note:
                    try:
                        self.out_p.send(msg)
                    except Exception:
                        pass
            self.ev_idx += 1
        self.score.set_time(now_t)
        if now_t >= self.score.total_dur:
            self.stop()

    def closeEvent(self, e):
        self.stop()
        if self.in_p:
            self.in_p.close()
        if self.out_p:
            self.out_p.close()
        e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    w = MidiPlayerWindow()
    w.show()
    sys.exit(app.exec())

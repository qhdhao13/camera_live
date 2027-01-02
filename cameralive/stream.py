# -*- coding: utf-8 -*-
"""低延迟实时取景取流：封装 lvstream 子进程与共享最新帧。"""
import os
import struct
import subprocess
import threading

from .paths import LVSTREAM_BIN, LVSTREAM_LOG, STATE_DIR


def readn(stream, n):
    buf = b""
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


class Stream:
    def __init__(self, binary=None, log_path=None):
        self.proc = None
        self.thread = None
        self.logf = None
        self.stop_ev = None
        self.lock = threading.Lock()
        self.latest = {"jpg": None, "ts": 0.0, "seq": 0, "gen": 0}
        self.gen = 0
        self.binary = binary or LVSTREAM_BIN
        self.log_path = log_path or LVSTREAM_LOG

    def start(self):
        self.stop()
        self.gen += 1
        gen = self.gen
        ev = threading.Event()
        self.stop_ev = ev
        env = os.environ.copy()
        env["LV_FRAMED"] = "1"
        try:
            os.makedirs(os.path.dirname(self.log_path) or STATE_DIR, exist_ok=True)
        except Exception:
            pass
        self.logf = open(self.log_path, "w")
        self.proc = subprocess.Popen([self.binary],
                                     stdout=subprocess.PIPE, stderr=self.logf,
                                     env=env, bufsize=0)
        self.thread = threading.Thread(target=self._reader,
                                       args=(self.proc, ev, gen), daemon=True)
        self.thread.start()

    def _reader(self, proc, ev, gen):
        stream = proc.stdout
        while not ev.is_set():
            hdr = readn(stream, 12)
            if hdr is None:
                break
            size, ts_us = struct.unpack("<IQ", hdr)
            if size == 0 or size > 20_000_000:
                break
            jpg = readn(stream, size)
            if jpg is None:
                break
            if ev.is_set():
                break
            with self.lock:
                self.latest = {"jpg": jpg, "ts": ts_us / 1_000_000.0,
                               "seq": self.latest["seq"] + 1, "gen": gen}

    def stop(self):
        ev = self.stop_ev
        if ev is not None:
            ev.set()
        p = self.proc
        self.proc = None
        if p is not None:
            try:
                p.terminate()
            except Exception:
                pass
            try:
                p.wait(timeout=8)
            except Exception:
                try:
                    p.kill(); p.wait(timeout=2)
                except Exception:
                    pass
        if self.logf is not None:
            try:
                self.logf.close()
            except Exception:
                pass
            self.logf = None
        if self.thread is not None:
            self.thread.join(timeout=1.0)
            self.thread = None

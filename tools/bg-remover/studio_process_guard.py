"""Cancellation watchdog for blocking FFmpeg pipe operations."""
import threading
import subprocess


def reap_process(process):
    if process is None:
        return
    if process.poll() is None:
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(process, name, None)
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def capture(command, *, timeout, stop=None, **process_options):
    if stop is None:
        return subprocess.run(command, capture_output=True, timeout=timeout, **process_options)
    guard = ProcessGuard(stop)
    guard.check()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **process_options)
    try:
        guard.start(process)
        stdout, stderr = process.communicate(timeout=timeout)
        guard.check()
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
    finally:
        guard.close()
        reap_process(process)


class ProcessGuard:
    def __init__(self, stop):
        self.stop = stop
        self.done = threading.Event()
        self.thread = None

    def check(self):
        if self.stop.is_set():
            raise InterruptedError("Operación cancelada.")

    def start(self, *processes):
        def watch():
            while not self.done.wait(0.1):
                if self.stop.is_set():
                    for process in processes:
                        try:
                            if process.poll() is None:
                                process.kill()
                        except OSError:
                            pass
                    return
        self.thread = threading.Thread(target=watch, daemon=True)
        self.thread.start()

    def close(self):
        self.done.set()
        if self.thread is not None:
            self.thread.join(timeout=2)

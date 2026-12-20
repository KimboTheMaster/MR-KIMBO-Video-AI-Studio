import threading
import unittest
from unittest.mock import Mock
from studio_process_guard import ProcessGuard, reap_process


class ProcessGuardTests(unittest.TestCase):
    def test_cancel_kills_both_processes(self):
        stop = threading.Event()
        guard = ProcessGuard(stop)
        self.addCleanup(guard.close)
        killed = threading.Event()
        reader, writer = Mock(), Mock()
        reader.poll.return_value = writer.poll.return_value = None
        writer.kill.side_effect = killed.set
        guard.start(reader, writer)
        stop.set()
        self.assertTrue(killed.wait(3))
        reader.kill.assert_called_once()
        writer.kill.assert_called_once()
        with self.assertRaises(InterruptedError):
            guard.check()

    def test_cleanup_waits_and_closes_pipes(self):
        process = Mock()
        process.poll.return_value = None
        reap_process(process)
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=5)
        process.stdin.close.assert_called_once()
        process.stdout.close.assert_called_once()

import threading
import unittest
from unittest.mock import Mock

import webcam_gui_xe_nhom6 as app


class SerialReceptionTests(unittest.TestCase):
    def test_partial_lines_are_reassembled(self):
        receiver = app.ParkingWebcamApp.__new__(app.ParkingWebcamApp)
        receiver.serial_stop = threading.Event()
        receiver.serial_running = True
        receiver.serial_running = True
        receiver.event_queue = app.queue.Queue()
        connection = Mock()
        chunks = iter([b"CAM,EN", b"", b"TRY,A7FF5277,1700000000\r\n",
                       b"CAM,EXIT,A7FF5277,1700000001\n"])

        def read():
            try:
                return next(chunks)
            except StopIteration:
                receiver.serial_stop.set()
                return b""

        connection.readline.side_effect = read
        receiver.serial_conn = connection
        receiver._serial_reader_loop()
        events = [receiver.event_queue.get_nowait() for _ in range(2)]
        self.assertEqual([e[:2] for e in events],
                         [("ENTRY", "A7FF5277"), ("EXIT", "A7FF5277")])
        self.assertTrue(receiver.event_queue.empty())

    def test_capture_error_does_not_stop_next_event(self):
        receiver = app.ParkingWebcamApp.__new__(app.ParkingWebcamApp)
        receiver.closing = False
        receiver.event_queue = app.queue.Queue()
        receiver.event_queue.put(("ENTRY", "1111", "now"))
        receiver.event_queue.put(("EXIT", "1111", "now"))
        receiver._capture_and_save = Mock(side_effect=[ValueError("test"), True])
        receiver.status_var = Mock()
        receiver.root = Mock()
        receiver._process_event_queue()
        self.assertEqual(receiver._capture_and_save.call_count, 2)
        receiver.root.after.assert_called_once()


if __name__ == "__main__":
    unittest.main()

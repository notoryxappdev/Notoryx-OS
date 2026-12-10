"""Raw USB serial access with only the standard library (termios).

The port is opened in raw 8N1 mode. HUPCL is cleared so closing the port does
not drop DTR, which resets some ESP32 boards.
"""

from __future__ import annotations

import os
import select
import termios

BAUD_RATES = {
    9600: termios.B9600,
    19200: termios.B19200,
    38400: termios.B38400,
    57600: termios.B57600,
    115200: termios.B115200,
}


class SerialPort:
    """A raw serial port. Opening it never writes anything to the device."""

    def __init__(self, path: str, baud: int = 115200) -> None:
        if baud not in BAUD_RATES:
            raise ValueError(f"unsupported baud rate: {baud}")
        if not str(path).startswith("/dev/"):
            raise ValueError("serial port path must be under /dev/")
        self.path = str(path)
        self.baud = baud
        self._fd: int | None = None

    def open(self) -> None:
        if self._fd is not None:
            return
        fd = os.open(self.path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            attrs = termios.tcgetattr(fd)
            iflag, oflag, cflag, lflag, _ispeed, _ospeed, cc = attrs
            iflag &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP
                       | termios.INLCR | termios.IGNCR | termios.ICRNL | termios.IXON
                       | termios.IXOFF | termios.IXANY)
            oflag &= ~termios.OPOST
            lflag &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
            cflag &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.HUPCL)
            cflag |= termios.CS8 | termios.CREAD | termios.CLOCAL
            if hasattr(termios, "CRTSCTS"):
                cflag &= ~termios.CRTSCTS
            cc = list(cc)
            cc[termios.VMIN] = 0
            cc[termios.VTIME] = 0
            speed = BAUD_RATES[self.baud]
            termios.tcsetattr(fd, termios.TCSANOW, [iflag, oflag, cflag, lflag, speed, speed, cc])
            termios.tcflush(fd, termios.TCIFLUSH)
        except Exception:
            os.close(fd)
            raise
        self._fd = fd

    def is_open(self) -> bool:
        return self._fd is not None

    def read(self, timeout: float, size: int = 4096) -> bytes:
        """Return available bytes, or b"" after ``timeout`` seconds.

        Raises ConnectionError when the device has gone away.
        """
        if self._fd is None:
            raise ConnectionError(f"{self.path} is not open")
        ready, _, _ = select.select([self._fd], [], [], max(0.0, timeout))
        if not ready:
            return b""
        try:
            data = os.read(self._fd, size)
        except BlockingIOError:
            return b""
        if not data:
            # Readable with no data means the USB device was unplugged.
            raise ConnectionError(f"{self.path} disconnected")
        return data

    def write(self, data: bytes, timeout: float = 2.0) -> None:
        """Write host commands to the device (not radio transmissions)."""
        if self._fd is None:
            raise ConnectionError(f"{self.path} is not open")
        view = memoryview(bytes(data))
        while view:
            _, ready, _ = select.select([], [self._fd], [], timeout)
            if not ready:
                raise TimeoutError(f"write to {self.path} timed out")
            written = os.write(self._fd, view)
            view = view[written:]

    def close(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            os.close(fd)

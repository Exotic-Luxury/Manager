"""Controlled SMTP receiver, restricted to synthetic .test recipients."""

from pathlib import Path
from socketserver import StreamRequestHandler, ThreadingTCPServer
from uuid import uuid4


class Receiver(StreamRequestHandler):
    def reply(self, line: bytes) -> None:
        self.wfile.write(line + b"\r\n")
        self.wfile.flush()

    def handle(self) -> None:
        self.reply(b"220 mail-capture ESMTP")
        while line := self.rfile.readline(65536):
            command = line.strip().upper()
            if command.startswith((b"EHLO", b"HELO")):
                self.reply(b"250 mail-capture")
            elif command.startswith(b"MAIL FROM:"):
                self.reply(b"250 OK")
            elif command.startswith(b"RCPT TO:"):
                self.reply(b"250 OK" if b".TEST>" in command else b"550 Synthetic .test recipients only")
            elif command == b"DATA":
                self.reply(b"354 End data with <CRLF>.<CRLF>")
                data = []
                while part := self.rfile.readline(65536):
                    if part == b".\r\n":
                        break
                    data.append(part[1:] if part.startswith(b"..") else part)
                path = Path("/capture") / f"{uuid4().hex}.eml"
                path.write_bytes(b"".join(data))
                path.chmod(0o600)
                self.reply(b"250 Captured")
            elif command == b"QUIT":
                self.reply(b"221 Bye")
                return
            elif command in (b"NOOP", b"RSET"):
                self.reply(b"250 OK")
            else:
                self.reply(b"502 Unsupported command")


if __name__ == "__main__":
    with ThreadingTCPServer(("0.0.0.0", 2525), Receiver) as server:
        server.serve_forever()

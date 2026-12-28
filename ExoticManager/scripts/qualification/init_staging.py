"""Generate fresh local staging configuration and a private TLS CA, without overwriting files."""

from __future__ import annotations

import argparse
import base64
import os
import secrets
import subprocess
from pathlib import Path


def init(directory: Path, qualification: bool) -> None:
    directory = directory.resolve()
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    tls = directory / "tls"
    tls.mkdir(mode=0o700)
    os.umask(0o077)
    root_key, root_crt = tls / "ca.key", tls / "ca.crt"
    server_key, server_csr, server_crt = (tls / name for name in ("server.key", "server.csr", "server.crt"))

    def openssl(*args: str) -> None:
        subprocess.run(["openssl", *args], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    openssl("req", "-x509", "-newkey", "rsa:3072", "-nodes", "-sha256", "-days", "30",
            "-subj", "/CN=ExoticManager local staging CA",
            "-addext", "basicConstraints=critical,CA:TRUE", "-keyout", str(root_key), "-out", str(root_crt))
    openssl("req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost",
            "-keyout", str(server_key), "-out", str(server_csr))
    extension = tls / "server.ext"
    extension.write_text("basicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\n"
                         "extendedKeyUsage=serverAuth\n"
                         "subjectAltName=DNS:localhost,DNS:host.docker.internal,IP:127.0.0.1\n")
    openssl("x509", "-req", "-in", str(server_csr), "-CA", str(root_crt), "-CAkey", str(root_key),
            "-CAcreateserial", "-days", "30", "-sha256", "-extfile", str(extension), "-out", str(server_crt))
    root_crt.chmod(0o644)  # Public trust anchor readable by the unprivileged qualification worker.
    env_path = directory / "staging.env"
    example = Path(__file__).resolve().parents[2] / "infra" / "staging.env.example"
    values = dict(line.split("=", 1) for line in example.read_text().splitlines() if "=" in line)
    values.update(
        DJANGO_SECRET_KEY=secrets.token_urlsafe(48),
        POSTGRES_PASSWORD=secrets.token_urlsafe(32),
        WEBHOOK_ENCRYPTION_KEYS=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        OBSERVABILITY_METRICS_TOKEN=secrets.token_urlsafe(32),
        STAGING_ENV_FILE=str(env_path),
        STAGING_TLS_DIR=str(tls),
    )
    if qualification:
        values.update(WEBHOOK_ALLOWED_HOSTS="host.docker.internal",
                      WEBHOOK_ALLOWED_PRIVATE_HOSTS="host.docker.internal",
                      WEBHOOK_ALLOWED_PORTS="8449",
                      QUALIFICATION_PASSWORD=secrets.token_urlsafe(24))
    with env_path.open("x") as stream:
        for name, value in values.items():
            stream.write(f"{name}={value}\n")
    print(f"Configuración privada creada en {directory}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--qualification", action="store_true")
    args = parser.parse_args()
    init(args.directory, args.qualification)

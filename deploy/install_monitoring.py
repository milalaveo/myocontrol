"""Install the monitoring sidecar over an existing verified SSH connection.

Transfers private Telegram configuration over SSH stdin, never via arguments.
Only monitoring containers are started; existing applications are not restarted.
"""

import argparse
import io
from pathlib import Path
import shlex
import subprocess
import tarfile


REMOTE = r'''
import io,json,os,pathlib,secrets,subprocess,sys,tarfile
root=pathlib.Path(sys.argv[1])
if not root.is_absolute() or str(root) in ('/','/srv'):
    raise SystemExit('Choose a dedicated absolute monitoring directory')
root.mkdir(parents=True,exist_ok=True,mode=0o700)
root=root.resolve()
with tarfile.open(fileobj=io.BytesIO(sys.stdin.buffer.read()),mode='r:gz') as archive:
    for member in archive:
        target=(root/member.name).resolve()
        if not member.isfile() or not target.is_relative_to(root):
            raise SystemExit('Unsafe archive entry')
        content=archive.extractfile(member).read()
        if target.exists() and target.read_bytes()!=content:
            if member.name.startswith('private/'):
                raise SystemExit('Existing private file differs; rotate it separately')
            backup=target.with_name(target.name+'.previous')
            if not backup.exists():
                backup.write_bytes(target.read_bytes())
            temporary=target.with_name(target.name+'.next')
            temporary.write_bytes(content)
            os.replace(temporary,target)
        target.parent.mkdir(parents=True,exist_ok=True)
        if not target.exists():
            with target.open('xb') as output:
                output.write(content)
        target.chmod(0o644)
(root/'private').chmod(0o700)
settings=root/'.env'
if not settings.exists():
    with settings.open('x') as output:
        output.write('GRAFANA_PASSWORD='+secrets.token_urlsafe(36)+'\n')
    settings.chmod(0o600)
command=['docker','compose','--project-name','myocontrol-observability','-f','compose.monitoring.yaml','--profile','observability']
subprocess.run(command+['config','--quiet'],cwd=root,check=True)
subprocess.run(command+['run','--rm','--no-deps','--entrypoint','/bin/amtool','alertmanager','check-config','/etc/alertmanager/alertmanager.yml'],cwd=root,check=True)
subprocess.run(command+['up','-d','--force-recreate','--wait','--wait-timeout','120'],cwd=root,check=True)
print(json.dumps({'event':'monitoring_installed','directory':str(root)}),flush=True)
'''


def archive(root, private):
    buffer = io.BytesIO()
    paths = [root / "compose.yaml", root / "compose.monitoring.yaml"]
    paths.extend(path for path in (root / "observability").rglob("*") if path.is_file() and path.suffix in {".yml", ".json", ".py"})
    with tarfile.open(fileobj=buffer, mode="w:gz") as output:
        for path in paths:
            output.add(path, arcname=path.relative_to(root).as_posix())
        for source, target in (("alertmanager.yml", "private/alertmanager.yml"), ("bot-token", "private/bot-token")):
            output.add(private / source, arcname=target)
    return buffer.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="SSH user@host")
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--known-hosts", type=Path, required=True)
    parser.add_argument("--ssh", default="ssh")
    parser.add_argument("--remote-directory", default="/srv/myocontrol-observability")
    parser.add_argument("--telegram-directory", type=Path, default=Path("data/artifacts/alertmanager-telegram"))
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    payload = archive(root, args.telegram_directory)
    command = [args.ssh, "-i", str(args.identity), "-o", f"UserKnownHostsFile={args.known_hosts}", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--", args.host,
               "python3 -c " + shlex.quote(REMOTE) + " " + shlex.quote(args.remote_directory)]
    subprocess.run(command, input=payload, check=True)


if __name__ == "__main__":
    main()

"""Register a dedicated deployment runner using the current gh login and SSH.

Run once from the maintainer's computer. The short-lived registration token is
transferred over SSH stdin and is never written to the repository or printed.
"""

import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess


REMOTE = r'''
import grp,hashlib,io,json,os,pathlib,pwd,shutil,subprocess,sys,tarfile,urllib.request
settings=json.load(sys.stdin)
def run(command,**kwargs):
    if subprocess.run(command,**kwargs).returncode:
        raise SystemExit('Runner setup command failed; registration credentials were withheld')
root=pathlib.Path('/opt/myocontrol-runner')
root.mkdir(mode=0o700,exist_ok=True)
try:
    account=pwd.getpwnam('myocontrol-ci')
except KeyError:
    run(['useradd','--system','--user-group','--create-home','--shell','/bin/bash','myocontrol-ci'])
    account=pwd.getpwnam('myocontrol-ci')
run(['usermod','-aG','docker','myocontrol-ci'])
os.chown(root,account.pw_uid,account.pw_gid)
if not all(shutil.which(name) for name in ('git','gh')):
    run(['apt-get','update','-qq'])
    run(['apt-get','install','-y','--no-install-recommends','git','gh'])
if not (root/'.runner').exists():
    with urllib.request.urlopen(settings['download_url'],timeout=60) as response:
        data=response.read()
    if hashlib.sha256(data).hexdigest()!=settings['sha256_checksum']:
        raise SystemExit('Official runner archive checksum mismatch')
    with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as archive:
        # Debian's older Python 3.11 does not expose tar extraction filters.
        # Validate paths and link targets before extracting the verified archive.
        for member in archive.getmembers():
            target=(root/member.name).resolve()
            if not target.is_relative_to(root) or member.isdev() or member.isfifo():
                raise SystemExit('Unsafe runner archive entry')
            if member.issym() and not (target.parent/member.linkname).resolve().is_relative_to(root):
                raise SystemExit('Unsafe runner archive symlink')
            if member.islnk() and not (root/member.linkname).resolve().is_relative_to(root):
                raise SystemExit('Unsafe runner archive hard link')
        archive.extractall(root)
    run(['chown','-R','myocontrol-ci:myocontrol-ci',str(root)])
    run([str(root/'bin/installdependencies.sh')],cwd=root)
    run(['runuser','-u','myocontrol-ci','--',str(root/'config.sh'),'--unattended',
         '--url','https://github.com/'+settings['repository'],'--token',settings['registration_token'],
         '--name','myocontrol-production','--labels','myocontrol-deploy','--work','_work'],cwd=root)
group=grp.getgrnam('myocontrol-ci').gr_gid
for directory in ('/srv/myocontrol','/srv/myocontrol-releases'):
    path=pathlib.Path(directory)
    path.mkdir(exist_ok=True)
    os.chown(path,0,group)
    path.chmod(0o770)
for filename in ('/srv/myocontrol/.env','/srv/myocontrol/compose.homelab.yaml'):
    path=pathlib.Path(filename)
    os.chown(path,0,group)
    path.chmod(0o640)
if not list(pathlib.Path('/etc/systemd/system').glob('actions.runner.*myocontrol-production*.service')):
    run([str(root/'svc.sh'),'install','myocontrol-ci'],cwd=root)
run([str(root/'svc.sh'),'start'],cwd=root)
print(json.dumps({'event':'deployment_runner_started','name':'myocontrol-production'}))
'''


def github(path, method="GET"):
    return json.loads(subprocess.check_output(["gh", "api", "--method", method, path], text=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--known-hosts", type=Path, required=True)
    parser.add_argument("--ssh", default="ssh")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", args.repository):
        raise SystemExit("Invalid repository name")
    downloads = github(f"repos/{args.repository}/actions/runners/downloads")
    package = next(item for item in downloads if item["os"] == "linux" and item["architecture"] == "x64")
    settings = {
        "repository": args.repository,
        "download_url": package["download_url"],
        "sha256_checksum": package["sha256_checksum"],
        "registration_token": github(f"repos/{args.repository}/actions/runners/registration-token", "POST")["token"],
    }
    command = [args.ssh, "-i", str(args.identity), "-o", f"UserKnownHostsFile={args.known_hosts}", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", "--", args.host, "python3 -c " + shlex.quote(REMOTE)]
    if subprocess.run(command, input=json.dumps(settings).encode()).returncode:
        raise SystemExit("Runner installation failed; no registration token was printed")


if __name__ == "__main__":
    main()

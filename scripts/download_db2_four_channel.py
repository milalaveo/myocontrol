"""Download only E1 MAT members from official DB2 ZIPs using HTTP byte ranges.

No credentials or mirrors; archive CRC is checked by zipfile. Existing files are
preserved. Dataset terms: https://ninapro.hevs.ch/instructions/DB2.html
"""

import argparse
import io
import json
from pathlib import Path
import shutil
import urllib.request
import zipfile


class RemoteZip(io.RawIOBase):
    def __init__(self, url):
        self.url, self.position = url, 0
        with urllib.request.urlopen(
            urllib.request.Request(url, method="HEAD"), timeout=60
        ) as response:
            self.size = int(response.headers["Content-Length"])

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=0):
        self.position = offset + (
            self.position if whence == 1 else self.size if whence == 2 else 0
        )
        return self.position

    def read(self, size=-1):
        stop = self.size if size < 0 else min(self.size, self.position + size)
        if stop <= self.position:
            return b""
        request = urllib.request.Request(
            self.url, headers={"Range": f"bytes={self.position}-{stop-1}"}
        )
        with urllib.request.urlopen(request, timeout=180) as response:
            if response.status != 206:
                raise ValueError(
                    "Server did not honor byte range; refusing an unexpected full download"
                )
            data = response.read()
        if len(data) != stop - self.position:
            raise ValueError("Incomplete HTTP range")
        self.position = stop
        return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--subjects", default="1-10")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    first, last = map(int, args.subjects.split("-"))
    for subject in range(first, last + 1):
        name = f"S{subject}_E1_A1.mat"
        destination = args.out / name
        if destination.exists():
            print(f"Preserving {destination}", flush=True)
            continue
        url = f"https://ninapro.hevs.ch/files/DB2_Preproc/DB2_s{subject}.zip"
        print(f"Downloading {name} from {url}", flush=True)
        with zipfile.ZipFile(RemoteZip(url)) as archive:
            members = [n for n in archive.namelist() if n.split("/")[-1] == name]
            if len(members) != 1:
                raise ValueError(f"Expected exactly one {name}")
            temporary = destination.with_suffix(".partial")
            temporary.write_bytes(archive.read(members[0]))
            temporary.replace(destination)
        destination.with_suffix(".origin.json").write_text(
            json.dumps({"url": url, "member": members[0]}, indent=2)
        )
        print(f"Saved {destination.stat().st_size} bytes", flush=True)


if __name__ == "__main__":
    main()

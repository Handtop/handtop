"""Read one public asset. The publisher runs this in a process with a wall-clock timeout."""

from http.client import HTTPException
import re
import sys
from urllib.parse import urljoin
from urllib.request import HTTPErrorProcessor, Request, build_opener

from contract import https_link, require


class RawResponses(HTTPErrorProcessor):
    def http_response(self, request, response):
        # Handle statuses here so urllib never drains an intermediate redirect body.
        return response

    https_response = http_response


def download(url, cap):
    opener = build_opener(RawResponses())
    for redirects in range(4):
        require(https_link(url), "release download URL must use HTTPS")
        request = Request(url, headers={"Cache-Control": "no-cache"})
        with opener.open(request, timeout=10) as response:
            status = response.status
            if status in (301, 302, 303, 307, 308):
                require(redirects < 3, "release download exceeded three redirects")
                location = response.headers.get("Location")
                require(location, "release download redirect has no Location")
                url = urljoin(url, location)
                continue
            require(status == 200, f"release download returned HTTP {status}, expected 200")
            lengths = response.headers.get_all("Content-Length", [])
            declared = None
            if lengths:
                require(len(lengths) == 1 and re.fullmatch(r"[0-9]+", lengths[0]),
                        "invalid release download Content-Length")
                declared = int(lengths[0])
                require(declared <= cap, "public release asset exceeds its size limit")
            raw = response.read(cap + 1)
            require(len(raw) <= cap, "public release asset exceeds its size limit")
            require(declared is None or declared == len(raw),
                    "release download Content-Length differs from the bytes received")
            return raw


def main():
    try:
        url, cap = sys.argv[1:]
        sys.stdout.buffer.write(download(url, int(cap)))
    except (OSError, ValueError, HTTPException) as exc:
        print(f"Public release download failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

import http.client
import os
import pathlib
import posixpath
import shutil
import socket
import time
import typing as T
import urllib.error
import urllib.request
import zipfile

from ._version import __version__

if T.TYPE_CHECKING:
    from hatchling.bridge.app import Application


USER_AGENT = f"hatch-robotpy/{__version__}"
DOWNLOAD_TIMEOUT = 30
DOWNLOAD_RETRIES = 3
RETRYABLE_HTTP_ERRORS = (408, 429, 500, 502, 503, 504)


def _download(url: str, destination: pathlib.Path) -> None:
    for attempt in range(DOWNLOAD_RETRIES + 1):
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as ufp:
                with destination.open("wb") as fp:
                    shutil.copyfileobj(ufp, fp)
            return
        except urllib.error.HTTPError as exc:
            if attempt == DOWNLOAD_RETRIES or exc.code not in RETRYABLE_HTTP_ERRORS:
                raise
            exc.close()
        except (
            urllib.error.URLError,
            ConnectionError,
            TimeoutError,
            socket.timeout,
            http.client.IncompleteRead,
        ):
            if attempt == DOWNLOAD_RETRIES:
                raise
        time.sleep(2**attempt)


def download_file(url: str, cache: pathlib.Path) -> T.Tuple[pathlib.Path, bool]:
    """
    :returns: path of file, and whether it was already cached
    """

    fname = posixpath.basename(url)
    cached_fname = cache / fname
    present = cached_fname.exists()

    if not present:
        tmp_cached_fname = cached_fname.with_suffix(".tmp")
        try:
            _download(url, tmp_cached_fname)
            os.replace(tmp_cached_fname, cached_fname)
        except Exception:
            tmp_cached_fname.unlink(missing_ok=True)
            raise

    return cached_fname, present


def _set_mtime(info: zipfile.ZipInfo, dst: pathlib.Path):
    ftime = time.mktime(info.date_time + (0, 0, -1))
    os.utime(dst, (ftime, ftime))


def extract_zip(
    fname: pathlib.Path, to: T.Dict[str, pathlib.Path], app: "Application"
) -> T.List[pathlib.Path]:
    """
    Utility method intended to be useful for downloading/extracting
    third party source zipfiles

    :param cache: directory to cache downloads to
    :param to: is a dict of {src: dst}
    """
    extracted: T.List[pathlib.Path] = []

    app.display_info(f"Extracting {fname.name}")

    with zipfile.ZipFile(fname) as z:
        for src, dst in to.items():
            info = None
            if src != "":
                # if is directory, copy whole thing recursively
                try:
                    info = z.getinfo(src)
                except KeyError as e:
                    osrc = src
                    src = src + "/"
                    try:
                        info = z.getinfo(src)
                    except KeyError:
                        info = None
                    if info is None:
                        msg = f"error extracting {osrc} from {fname}"
                        raise ValueError(msg) from e

                assert info is not None
                src = info.filename

            if src == "" or (info is not None and info.is_dir()):
                ilen = len(src)
                for minfo in z.infolist():
                    if minfo.is_dir():
                        continue
                    srcname = posixpath.normpath(minfo.filename)
                    if srcname.startswith(src):
                        dstname = dst / srcname[ilen:]
                        dstname.parent.mkdir(parents=True, exist_ok=True)

                        with z.open(minfo.filename, "r") as zfp, open(
                            dstname, "wb"
                        ) as fp:
                            shutil.copyfileobj(zfp, fp)

                        _set_mtime(minfo, dstname)

                        app.display_info(f"- {srcname} => {dstname}")
                        extracted.append(dstname)
            else:
                # otherwise write a single file
                dst.parent.mkdir(parents=True, exist_ok=True)
                with z.open(src, "r") as zfp, open(dst, "wb") as fp:
                    shutil.copyfileobj(zfp, fp)

                info = z.getinfo(src)
                _set_mtime(info, dst)

                app.display_info(f"- {src} => {dst}")
                extracted.append(dst)

        return extracted

#!/usr/bin/env python3
"""Build one zip per PSD pack and store it in the "PSD STORE ZIPS" Drive folder.

Runs inside GitHub Actions with a short-lived Google token (Workload Identity
Federation) or a service-account key. Nothing here talks to Cloudflare: the
worker decides freshness by comparing the signature written into the zip's
appProperties with the signature of the pack folder's current files.

Signature format, identical on the worker side:
    sha256("\n".join(f"{id}:{size}:{modifiedTime}" for files sorted by name))
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("DRIVE_API_BASE", "https://www.googleapis.com/drive/v3")
UPLOAD = os.environ.get("DRIVE_UPLOAD_BASE", "https://www.googleapis.com/upload/drive/v3")
STORE_FOLDER = os.environ.get("STORE_FOLDER_ID", "1z3mI8_FaXuPD4HYlQXrY9dXQDhVXfuuH")
ZIPS_FOLDER = os.environ.get("ZIPS_FOLDER_ID", "1PkkcWUqbzGGxmecGMOAUtSLRWMjx0vYJ")
ONLY = (os.environ.get("PACK") or "all").strip()
DRY = os.environ.get("DRY_RUN") == "1"
CHUNK = int(os.environ.get("UPLOAD_CHUNK") or 32 * 1024 * 1024)
MIN_FILES = 2  # a one-file pack needs no zip


def token():
    t = os.environ.get("ACCESS_TOKEN")
    if t:
        return t.strip()
    return subprocess.check_output(["gcloud", "auth", "print-access-token"], text=True).strip()


TOKEN = None


def req(url, method="GET", body=None, headers=None, raw=False):
    h = {"Authorization": "Bearer " + TOKEN}
    if headers:
        h.update(headers)
    data = body
    if body is not None and not isinstance(body, (bytes, bytearray)):
        data = json.dumps(body).encode()
        h.setdefault("Content-Type", "application/json; charset=UTF-8")
    r = urllib.request.Request(url, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(r, timeout=180) as resp:
            payload = resp.read()
            if raw:
                return resp, payload
            return json.loads(payload or b"{}"), resp.headers
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:600]
        raise SystemExit("Drive API %s %s failed: %s %s" % (method, url, e.code, detail))


def q(s):
    return urllib.parse.quote(s, safe="")


def list_folder(folder_id):
    out, page = [], None
    while True:
        url = ("%s/files?q=%s&fields=nextPageToken,files(id,name,size,modifiedTime,mimeType,md5Checksum,appProperties)"
               "&pageSize=200&orderBy=name&supportsAllDrives=true&includeItemsFromAllDrives=true"
               % (API, q("'%s' in parents and trashed=false" % folder_id)))
        if page:
            url += "&pageToken=" + q(page)
        j, _ = req(url)
        out.extend(j.get("files", []))
        page = j.get("nextPageToken")
        if not page:
            return out


def signature(files):
    rows = sorted(f["name"] + "\t" + f["id"] for f in files)
    by_key = {f["name"] + "\t" + f["id"]: f for f in files}
    lines = []
    for k in rows:
        f = by_key[k]
        lines.append("%s:%s:%s" % (f["id"], f.get("size", "0"), f.get("modifiedTime", "")))
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def find_zip(product_id):
    url = ("%s/files?q=%s&fields=files(id,name,size,appProperties)"
           "&supportsAllDrives=true&includeItemsFromAllDrives=true"
           % (API, q("'%s' in parents and name='%s.zip' and trashed=false" % (ZIPS_FOLDER, product_id))))
    j, _ = req(url)
    files = j.get("files", [])
    return files[0] if files else None


def download(file_id, dest):
    url = "%s/files/%s?alt=media&supportsAllDrives=true" % (API, file_id)
    r = urllib.request.Request(url, headers={"Authorization": "Bearer " + TOKEN})
    with urllib.request.urlopen(r, timeout=600) as resp, open(dest, "wb") as fh:
        shutil.copyfileobj(resp, fh, 1024 * 1024)


def resumable(meta, size, file_id=None):
    url = "%s/files%s?uploadType=resumable&fields=id,name,size,appProperties&supportsAllDrives=true" % (
        UPLOAD, "/" + file_id if file_id else "")
    _, headers = req(url, method="POST", body=meta, headers={
        "X-Upload-Content-Type": "application/zip",
        "X-Upload-Content-Length": str(size),
    })
    loc = headers.get("Location") or headers.get("location")
    if not loc:
        raise SystemExit("no resumable session URI returned")
    return loc


def put_file(session, path):
    size = os.path.getsize(path)
    sent = 0
    with open(path, "rb") as fh:
        while sent < size:
            blob = fh.read(CHUNK)
            if not blob:
                break
            end = sent + len(blob) - 1
            h = {
                "Content-Length": str(len(blob)),
                "Content-Range": "bytes %d-%d/%d" % (sent, end, size),
                "Content-Type": "application/zip",
            }
            r = urllib.request.Request(session, data=blob, headers=h, method="PUT")
            try:
                with urllib.request.urlopen(r, timeout=600) as resp:
                    resp.read()
            except urllib.error.HTTPError as e:
                # 308 is the normal "keep going" answer when the final chunk is not reached
                if e.code != 308:
                    raise SystemExit("upload chunk at %d failed: %s %s" % (
                        sent, e.code, e.read().decode("utf-8", "replace")[:400]))
            sent = end + 1
            print("   uploaded %d/%d MB" % (sent // 1048576, size // 1048576), flush=True)
    return sent


def main():
    global TOKEN
    TOKEN = token()
    print("zips folder:", ZIPS_FOLDER, "| mode:", ONLY, "| dry run:", DRY, flush=True)
    products = [{"id": f["id"], "title": f["name"]}
                for f in list_folder(STORE_FOLDER)
                if f.get("mimeType") == "application/vnd.google-apps.folder"]
    todo = [p for p in products if ONLY in ("all", "", p["id"])]
    print("packs in the store folder: %d, selected: %d" % (len(products), len(todo)), flush=True)

    work = tempfile.mkdtemp(prefix="packzips-", dir=os.environ.get("RUNNER_TEMP") or None)
    results = []
    try:
        for p in todo:
            pid, title = p["id"], p.get("title") or p["id"]
            files = [f for f in list_folder(pid) if not f["name"].startswith(".")]
            if len(files) < MIN_FILES:
                print("\n== %s: %d file(s), no zip needed" % (title, len(files)), flush=True)
                results.append((title, "skipped", "single file"))
                continue
            sig = signature(files)
            total = sum(int(f.get("size") or 0) for f in files)
            existing = find_zip(pid)
            if existing and (existing.get("appProperties") or {}).get("sig") == sig:
                print("\n== %s: zip already current (%d files, %.1f GB)" % (title, len(files), total / 1e9), flush=True)
                results.append((title, "current", "%.1f GB" % (total / 1e9)))
                continue
            print("\n== %s: %d files, %.2f GB, building%s" % (
                title, len(files), total / 1e9, " (dry run)" if DRY else ""), flush=True)
            if DRY:
                results.append((title, "would build", "%.1f GB" % (total / 1e9)))
                continue

            stage = os.path.join(work, pid)
            os.makedirs(stage, exist_ok=True)
            used = set()
            for i, f in enumerate(files, 1):
                base = f["name"].replace("/", "_").replace("\\", "_").strip() or "file-%d" % i
                name, n = base, 2
                while name in used:                      # keep the buyer's own file names
                    stem, dot, ext = base.rpartition(".")
                    name = "%s (%d).%s" % (stem, n, ext) if dot else "%s (%d)" % (base, n)
                    n += 1
                used.add(name)
                dest = os.path.join(stage, name)
                print("   %d/%d %s" % (i, len(files), f["name"]), flush=True)
                download(f["id"], dest)
            zpath = os.path.join(work, pid + ".zip")
            subprocess.check_call(["zip", "-0", "-q", "-j", "-X", zpath] +
                                  sorted(os.path.join(stage, n) for n in os.listdir(stage)))
            shutil.rmtree(stage, ignore_errors=True)
            zsize = os.path.getsize(zpath)
            print("   zip %.2f GB" % (zsize / 1e9), flush=True)

            meta = {"name": pid + ".zip", "appProperties": {"sig": sig, "title": title,
                                                           "files": str(len(files)),
                                                           "built": __import__("datetime").datetime.utcnow().isoformat() + "Z"}}
            if existing:
                session = resumable(meta, zsize, existing["id"])
            else:
                meta["parents"] = [ZIPS_FOLDER]
                session = resumable(meta, zsize)
            put_file(session, zpath)
            os.remove(zpath)

            check = find_zip(pid)
            ok = check and int(check.get("size") or 0) == zsize
            print("   stored: %s (%s bytes)" % (check and check["id"], check and check.get("size")), flush=True)
            results.append((title, "built" if ok else "SIZE MISMATCH", "%.1f GB" % (zsize / 1e9)))
            if not ok:
                raise SystemExit("uploaded zip size does not match the local zip for " + title)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print("\n== summary", flush=True)
    for title, state, note in results:
        print(" - %-45s %-14s %s" % (title, state, note), flush=True)


if __name__ == "__main__":
    main()

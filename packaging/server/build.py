# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 21.12.2026
"""Cross-assemble a Linux amd64 OCI image without executing target code."""
import gzip
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CACHE = ROOT / "build/server4"
OUTPUT = ROOT / "dist/release"
VERSION = json.loads((ROOT / "packaging/release/components.json").read_bytes())["server"]["version"]
BUILD = "rc1"
TAG = f"officebridge-server:{VERSION}-{BUILD}"
NAME = f"OfficeBridge-Server-{VERSION}-{BUILD}-linux-amd64"
OCI = "application/vnd.oci.image."


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def fetch(url, digest, path, headers=None):
    if path.exists():
        data = path.read_bytes()
    else:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers or {}), timeout=180) as r:
            data = r.read()
    if sha(data) != digest:
        raise ValueError(f"Digest mismatch for {path.name}")
    if not path.exists():
        path.write_bytes(data)
    return data


def base_image(digest):
    blobs = {}
    token = None

    def load(identifier, kind="blobs"):
        nonlocal token
        key = identifier.removeprefix("sha256:")
        path = CACHE / key
        if not path.exists() and not token:
            with urllib.request.urlopen("https://auth.docker.io/token?service=registry.docker.io"
                                        "&scope=repository:library/python:pull", timeout=30) as reply:
                token = json.load(reply)["token"]
        return fetch(f"https://registry-1.docker.io/v2/library/python/{kind}/{identifier}",
                     key, path, {"Authorization": f"Bearer {token}", "Accept": OCI+"manifest.v1+json"})

    manifest = json.loads(load(digest, "manifests"))
    config = json.loads(load(manifest["config"]["digest"]))
    if (config["os"], config["architecture"]) != ("linux", "amd64"):
        raise ValueError("Wrong base platform")
    for layer, diff in zip(manifest["layers"], config["rootfs"]["diff_ids"], strict=True):
        data = load(layer["digest"])
        if "sha256:"+sha(gzip.decompress(data)) != diff:
            raise ValueError("Base layer mismatch")
        blobs["blobs/sha256/"+sha(data)] = data
    return blobs, manifest["layers"], config


def payload():
    files = {}
    for pattern in ("server/__init__.py", "server/__main__.py", "server/app.py", "server/objects.py",
                    "server/exchange.py", "server/webdav.py", "server/printing.py", "server/ipp.py", "server/ipp_codec.py", "server/store.py", "server/migrate.py", "web/app.js", "web/sha256.js",
                    "web/index.html", "web/style.css", "locales/*.json",
                    "officebridge_i18n.py", "officebridge_updates.py", "packaging/release/components.json", "LICENSE"):
        paths = list(ROOT.glob(pattern))
        if not paths:
            raise FileNotFoundError(pattern)
        for path in paths:
            if path.is_symlink() or not path.is_file():
                raise ValueError(path.name)
            files["app/"+path.relative_to(ROOT).as_posix()] = path.read_bytes().replace(b"\r\n", b"\n")
    wheels = CACHE / "wheels"
    wheels.mkdir(exist_ok=True)
    for line in (HERE / "requirements-linux.txt").read_text().splitlines():
        if not line or line.startswith("#"):
            continue
        pin, digest = line.split(" --hash=sha256:")
        project, version = pin.split("==")
        cached = [p for p in wheels.glob("*.whl") if sha(p.read_bytes()) == digest]
        if cached:
            data = cached[0].read_bytes()
        else:
            with urllib.request.urlopen(f"https://pypi.org/pypi/{project}/{version}/json", timeout=30) as r:
                asset = next(a for a in json.load(r)["urls"] if a["digests"]["sha256"] == digest)
            data = fetch(asset["url"], digest, wheels / Path(asset["filename"]).name)
        with zipfile.ZipFile(io.BytesIO(data)) as wheel:
            for name in wheel.namelist():
                if name.endswith("/"):
                    continue
                path = PurePosixPath(name)
                dest = "app/vendor/"+name
                if (path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name
                        or ".data/" in name or name.endswith(".pth") or dest in files):
                    raise ValueError(name)
                files[dest] = wheel.read(name)
    return files


def archive(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as tar:
        for name, data in sorted(files.items()):
            item = tarfile.TarInfo(name)
            item.size = len(data)
            item.mode = 0o755 if name.endswith((".sh", ".so")) else 0o644
            tar.addfile(item, io.BytesIO(data))
    return stream.getvalue()


def image(files):
    recipe = (HERE / "Dockerfile").read_text()
    digest = re.search(r"@(?P<base>sha256:[0-9a-f]{64})", recipe)["base"]
    blobs, layers, config = base_image(digest)
    labels = {"org.opencontainers.image.title": "OfficeBridge Server",
              "org.opencontainers.image.version": VERSION,
              "am.magnetoring.officebridge.build": BUILD,
              "org.opencontainers.image.licenses": "Apache-2.0",
              "org.opencontainers.image.authors": "Vagan Sarukhanov, Magnetoring LLC (Armenia), vagan@magnetoring.am"}
    settings = config["config"]
    for instruction in recipe.splitlines():
        if instruction.startswith(("#", "FROM ", "COPY ")) or not instruction:
            continue
        key, value = instruction.split(" ", 1)
        if key == "ENV":
            settings["Env"].append(value)
        elif key in ("CMD", "ENTRYPOINT"):
            settings[{"CMD":"Cmd", "ENTRYPOINT":"Entrypoint"}[key]] = json.loads(value)
        else:
            settings[{"USER":"User", "WORKDIR":"WorkingDir"}[key]] = value
    settings["Labels"] = labels

    def blob(data, media):
        key = sha(data)
        blobs["blobs/sha256/"+key] = data
        return dict(mediaType=OCI+media, digest="sha256:"+key, size=len(data))

    layer = archive(files)
    layers.append(blob(gzip.compress(layer, compresslevel=9, mtime=0), "layer.v1.tar+gzip"))
    config["rootfs"]["diff_ids"].append("sha256:"+sha(layer))
    config["history"].append({"created_by": "OfficeBridge Server " + VERSION})
    cfg = blob(encode(config), "config.v1+json")
    manifest = blob(encode(dict(schemaVersion=2, mediaType=OCI+"manifest.v1+json",
                                config=cfg, layers=layers)), "manifest.v1+json")
    manifest["annotations"] = {"org.opencontainers.image.ref.name": TAG,
                               "io.containerd.image.name": "docker.io/library/"+TAG}
    manifest["platform"] = dict(os="linux", architecture="amd64")
    blobs["oci-layout"] = encode({"imageLayoutVersion":"1.0.0"})
    blobs["index.json"] = encode(dict(schemaVersion=2, mediaType=OCI+"index.v1+json", manifests=[manifest]))
    blobs["manifest.json"] = encode([dict(Config="blobs/sha256/"+cfg["digest"][7:], RepoTags=[TAG],
                                         Layers=["blobs/sha256/"+l["digest"][7:] for l in layers])])
    return archive(blobs), cfg["digest"]


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    subprocess.run([sys.executable, "-B", str(ROOT / "officebridge_i18n.py"), "--check"], check=True)
    files = payload()
    # Optional conventional Docker build context uses exactly the same application tree.
    if "--docker" in sys.argv:
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            context = Path(tmp)
            for name, data in files.items():
                dest = context / "rootfs" / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            (context / "Dockerfile").write_bytes((HERE / "Dockerfile").read_bytes())
            subprocess.run(["docker", "build", "--platform=linux/amd64", "-t", TAG+"-dockerfile", str(context)], check=True)
            return
    tar, identifier = image(files)
    bundle = {name:(HERE / name).read_bytes().replace(b"\r\n", b"\n") for name in (
        "compose.yaml", "nginx.conf.example", "env.example", "manage.sh", "manage.py", "upgrade.py",
        "README.md", "requirements-linux.txt", "Dockerfile")}
    bundle["officebridge_updates.py"] = files["app/officebridge_updates.py"]
    bundle["updates.json"] = encode({
        Path(name).stem: {k:v for k,v in json.loads(raw)["messages"].items() if k.startswith("update.")}
        for name, raw in files.items() if name.startswith("app/locales/")})
    bundle.update({"image.tar":tar, "image.id":(identifier+"\n").encode(), "LICENSE":files["app/LICENSE"]})
    bundle["SHA256SUMS"] = "".join(f"{sha(data)}  {name}\n" for name, data in sorted(bundle.items())).encode()
    package = gzip.compress(archive({NAME+"/"+k:v for k,v in bundle.items()}), compresslevel=6, mtime=0)
    target = OUTPUT / (NAME+".tar.gz")
    checksum = sha(package)+"  "+target.name
    outputs = {target:package, OUTPUT / (target.name+".sha256"):(checksum+"\n").encode()}
    for path, content in outputs.items():
        if path.exists() and path.read_bytes() != content:
            raise FileExistsError(f"Different artifact already exists: {path.name}")
    for path, content in outputs.items():
        if not path.exists():
            with path.open("xb") as stream:
                stream.write(content)
    print(identifier, len(package), checksum)


if __name__ == "__main__":
    main()

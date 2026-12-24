# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026

"""Local isolation canaries. No user documents or existing credentials are accessed."""
import json
import os
from pathlib import Path
import socket
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform!="win32",reason="Windows AppContainer")


def test_container(tmp_path,monkeypatch):
    pytest.importorskip("pypdfium2")
    from agent import pdf_sandbox as box
    original = box.runtime
    script = r"""
# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026
import ctypes as c, socket, os, sys, json, subprocess
from pathlib import Path
from pdf_worker import restrict
restrict()
parent, path, port = json.loads(sys.stdin.readline())
results={}
for key,fn in {
    "read":lambda: Path(path).read_bytes(),
    "write":lambda: Path(path).write_bytes(b"modified"),
    "create":lambda: Path(path).with_name("added").touch(),
    "runtime":lambda: Path("extra.txt").touch(),
    "child":lambda: subprocess.run([sys.executable,"-c","pass"],check=True)
}.items():
    try:
        fn()
        results[key]=False
    except OSError as exc:
        results[key]=exc.winerror or exc.errno
k=c.WinDLL("kernel32",use_last_error=True)
results["parent"]=bool(k.OpenProcess(0x10,0,parent))
k.VirtualAlloc.restype=c.c_void_p
results["overlimit"]=bool(k.VirtualAlloc(None,800*1024**2,0x3000,4))
for label,host in [("loopback","127.0.0.1"),("outbound","192.0.2.1")]:
    with socket.socket() as sock:
        sock.settimeout(2)
        results[label]=sock.connect_ex((host,port))
print(json.dumps(results))
"""
    def canary(root):
        args = original(root)
        (root/"check.py").write_text(script)
        return args[:-1]+[str(root/"check.py")]
    monkeypatch.setattr(box,"runtime",canary)
    private = tmp_path/"settings.json"
    private.write_bytes(b"synthetic")
    with socket.socket() as server, box.isolated(15) as (source,target):
        server.bind(("127.0.0.1",0))
        server.listen(1)
        server.settimeout(.3)
        with socket.create_connection(server.getsockname(),timeout=1):
            server.accept()[0].close()
        source.write(json.dumps([os.getpid(),str(private),server.getsockname()[1]]).encode()+b"\n")
        source.close()
        result=json.loads(target.read(4000))
        with pytest.raises(socket.timeout):
            server.accept()
    assert private.read_bytes()==b"synthetic"
    for operation in ("read","write","create","runtime"):
        assert result[operation] in (5,13)
    assert result["child"] in (5,1816)
    assert not result["parent"] and not result["overlimit"]
    assert result["loopback"] in (10013,10035,10060)
    assert result["outbound"]==10013


def test_decoder_timeout(monkeypatch):
    pytest.importorskip("pypdfium2")
    from agent import pdf_sandbox as box
    original=box.runtime
    def hung(root):
        return original(root)[:-1]+["-c","import time;time.sleep(60)"]
    monkeypatch.setattr(box,"runtime",hung)
    start=time.monotonic()
    with pytest.raises(ValueError):
        with box.isolated(.4) as (source,target):
            source.close()
            assert target.read()==b""
    assert time.monotonic()-start<15


def _record_driver(pipe,op,args):
    from agent import winprint

    def consume(binding,ticket,sizes,bands,title,permit,record,cancelled):
        permit(len(sizes))
        record(27)
        assert not cancelled()
        assert bands.read(8)==b"abcdefgh"

    winprint._spool=consume
    winprint._driver(pipe,op,args)


def test_driver_protocol(monkeypatch):
    import io
    from agent import winprint
    events=[]
    monkeypatch.setattr(winprint,"_driver",_record_driver)
    winprint.spool({}, {}, [(2,1)], io.BytesIO(b"abcdefgh"), "synthetic",
                   events.append,events.append,lambda:False)
    assert events==[1,27]


def _failure_driver(pipe,op,args):
    from agent import winprint

    def fail(binding,ticket,sizes,bands,title,permit,record,cancelled):
        bands.stage("CreateDC")
        raise OSError(0,"sensitive fixture",None,5)

    winprint._spool=fail
    winprint._driver(pipe,op,args)


def test_safe_driver_error(monkeypatch):
    from agent import printing, winprint
    monkeypatch.setattr(winprint,"_driver",_failure_driver)
    with pytest.raises(winprint.DriverError) as error:
        winprint.spool({}, {}, [(1,1)], None, "synthetic",pytest.fail,pytest.fail,pytest.fail)
    msg=printing.diagnostic(error.value,"spool","abcd1234"+"f"*24)
    assert msg.params==dict(ref="abcd1234",phase="CreateDC",code="Win32 5")
    for lang in ("en","ru","hy"):
        assert "CreateDC" in msg.render(lang) and "sensitive" not in msg.render(lang)
    assert printing.diagnostic(winprint.DriverError("confirmation",timeout=True),"spool").params==dict(
        phase="confirmation",code="timeout",ref="-")
    assert printing.diagnostic(winprint.DriverError("confirmation"),"spool").params["code"]=="declined"
    assert "sensitive" not in str(printing.diagnostic(ValueError("sensitive"),"probe"))


def _simulated_gdi(pipe,op,args):
    from contextlib import contextmanager
    from agent import winprint

    class Device:
        def __init__(self):
            self.expected=iter(["StartDocW","StartPage","StretchDIBits","EndPage","EndDoc"])

        def __getattr__(self,name):
            assert next(self.expected)==name
            return lambda *args: 73

    @contextmanager
    def context(binding,ticket,stage):
        stage("CreateDC")
        device=Device()
        yield device,None,4961,7016
        assert next(device.expected,None) is None

    winprint._device_context=context
    winprint._driver(pipe,op,args)


def test_isolated_gdi_sequence(monkeypatch):
    import io
    from agent import winprint
    events=[]
    monkeypatch.setattr(winprint,"_driver",_simulated_gdi)
    winprint.spool({}, {}, [(2,1)], io.BytesIO(b"abcdefgh"), "synthetic",
                   events.append,events.append,lambda:False)
    assert events==[1,73]

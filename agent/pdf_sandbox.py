# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026

"""Windows AppContainer launch. Only the two pipe ends cross the boundary."""
import ctypes as c
from ctypes import wintypes as w
from contextlib import contextmanager, ExitStack
import importlib.util
import msvcrt
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile

import win32job

kernel = c.WinDLL("kernel32", use_last_error=True)
ptr = c.c_void_p


class Startup(c.Structure):
    _fields_ = [("cb",w.DWORD),("reserved",ptr),("desktop",ptr),("title",ptr),
                ("coordinates",w.DWORD*7),("flags",w.DWORD),("show",w.WORD),
                ("n",w.WORD),("data",ptr),("stdin",ptr),("stdout",ptr),("stderr",ptr),
                ("attributes",ptr)]


class Process(c.Structure):
    _fields_ = [("process",ptr),("thread",ptr),("pid",w.DWORD),("tid",w.DWORD)]


class Capabilities(c.Structure):
    _fields_ = [("sid",ptr),("groups",ptr),("count",w.DWORD),("reserved",w.DWORD)]


def check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


def runtime(root):
    """Stage only code in a fresh directory. Never grant access to the profile."""
    if getattr(sys,"frozen",False):
        exe = Path(sys.executable)
        shutil.copyfile(exe,root/exe.name)
        shutil.copytree(sys._MEIPASS,root/"_internal",copy_function=shutil.copyfile)
        return [str(root/exe.name),"--pdf-worker"]
    base = Path(sys.base_prefix)
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    for part in ("python.exe",version+".dll","python3.dll","vcruntime140.dll"):
        shutil.copyfile(base/part,root/part)
    for name in ("_ctypes.pyd","libffi-8.dll","_socket.pyd","select.pyd","_bz2.pyd",
                 "_lzma.pyd","_decimal.pyd","unicodedata.pyd","zlib1.dll"):
        shutil.copyfile(base/"DLLs"/name,root/name)
    with zipfile.ZipFile(root/"stdlib.zip","w") as archive:
        lib = base/"Lib"
        for folder in (lib,*(d for d in lib.iterdir() if d.is_dir() and d.name not in
                            ("site-packages","test","idlelib","tkinter","ensurepip","venv","turtledemo"))):
            for file in (folder.glob("*.py") if folder==lib else folder.rglob("*.py")):
                archive.write(file,file.relative_to(lib))
    (root/(version+"._pth")).write_text("stdlib.zip\n.\n",encoding="ascii")
    for package in ("pypdfium2","pypdfium2_raw","pypdfium2_cfg"):
        src = Path(importlib.util.find_spec(package).origin).parent
        shutil.copytree(src,root/package,ignore=shutil.ignore_patterns("__pycache__"),
                        copy_function=shutil.copyfile)
    shutil.copyfile(Path(__file__).with_name("pdf_worker.py"),root/"pdf_worker.py")
    return [str(root/"python.exe"),"-I","-B",str(root/"pdf_worker.py")]


def assign(job, process):
    check(kernel.AssignProcessToJobObject(ptr(int(job)),ptr(process)))


@contextmanager
def isolated(timeout=600):
    with ExitStack() as stack:
        root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="ob-decoder-")))
        sid = ptr()
        name = "OfficeBridge.Pdf."+secrets.token_hex(16)
        userenv = c.WinDLL("userenv")
        result = userenv.CreateAppContainerProfile(name,name,name,None,0,c.byref(sid))
        if result:
            raise OSError(result)
        def cleanup():
            result = userenv.DeleteAppContainerProfile(name)
            if result:
                raise OSError(result)
        stack.callback(cleanup)
        stack.callback(c.WinDLL("advapi32").FreeSid,sid)
        text = w.LPWSTR()
        check(c.WinDLL("advapi32").ConvertSidToStringSidW(sid,c.byref(text)))
        stack.callback(kernel.LocalFree,c.cast(text,ptr))
        subprocess.run([str(Path(os.environ["SystemRoot"])/"System32/icacls.exe"),str(root),
                        "/grant","*"+text.value+":(OI)(CI)(RX)"],check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL)
        args = runtime(root)
        job = win32job.CreateJobObject(None,"")
        stack.callback(job.Close)
        cls = win32job.JobObjectExtendedLimitInformation
        limits = win32job.QueryInformationJobObject(job,cls)
        basic = limits["BasicLimitInformation"]
        basic["LimitFlags"] = (win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE |
            win32job.JOB_OBJECT_LIMIT_ACTIVE_PROCESS | win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY)
        basic["ActiveProcessLimit"] = 1
        limits["ProcessMemoryLimit"] = 768*1024**2
        win32job.SetInformationJobObject(job,cls,limits)
        # JobObjectCpuRateControlInformation, ENABLE | HARD_CAP, 40 percent.
        rate = (w.DWORD*2)(5,4000)
        check(kernel.SetInformationJobObject(ptr(int(job)),15,c.byref(rate),c.sizeof(rate)))
        r,w1 = os.pipe()
        r1,w2 = os.pipe()
        source = stack.enter_context(os.fdopen(w1,"wb"))
        target = stack.enter_context(os.fdopen(r1,"rb"))
        reader = stack.enter_context(os.fdopen(r,"rb"))
        writer = stack.enter_context(os.fdopen(w2,"wb"))
        handles = (ptr*2)(msvcrt.get_osfhandle(r),msvcrt.get_osfhandle(w2))
        caps = Capabilities(sid,None,0,0)
        n = c.c_size_t()
        kernel.InitializeProcThreadAttributeList(None,2,0,c.byref(n))
        attrs = c.create_string_buffer(n.value)
        check(kernel.InitializeProcThreadAttributeList(attrs,2,0,c.byref(n)))
        stack.callback(kernel.DeleteProcThreadAttributeList,attrs)
        for key,value in ((0x20009,caps),(0x20002,handles)):
            check(kernel.UpdateProcThreadAttribute(attrs,0,key,c.byref(value),c.sizeof(value),None,None))
        si = Startup(cb=c.sizeof(Startup),flags=0x100,stdin=handles[0],stdout=handles[1],
                     stderr=handles[1],attributes=c.cast(attrs,ptr))
        pi = Process()
        env = c.create_unicode_buffer("\0".join(k+"="+os.environ[k] for k in ("LOCALAPPDATA","SystemRoot","USERPROFILE","WINDIR"))+"\0\0")
        for h in handles:
            os.set_handle_inheritable(h,True)
        cmd = c.create_unicode_buffer(subprocess.list2cmdline(args))
        check(kernel.CreateProcessW(args[0],cmd,None,None,True,0x08080404,env,str(root),c.byref(si),c.byref(pi)))
        reader.close()
        writer.close()
        process = ptr(pi.process)
        thread = ptr(pi.thread)
        timer = threading.Timer(timeout,kernel.TerminateProcess,args=(process,1))
        try:
            assign(job,pi.process)
            check(kernel.ResumeThread(thread)!=-1)
            timer.start()
            yield source,target
            check(kernel.WaitForSingleObject(process,10000)==0)
            code = w.DWORD()
            check(kernel.GetExitCodeProcess(process,c.byref(code)))
            if code.value:
                raise ValueError("Decoder stopped")
        finally:
            timer.cancel()
            if timer.ident is not None:
                timer.join()
            kernel.TerminateProcess(process,1)
            kernel.WaitForSingleObject(process,5000)
            kernel.CloseHandle(thread)
            kernel.CloseHandle(process)

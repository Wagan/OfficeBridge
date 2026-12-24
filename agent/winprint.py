# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026
"""Windows print adapter. No shell verbs, default printer or persistent preference changes."""
import ctypes as ct
from contextlib import contextmanager
import hashlib
import json
import struct

PAPER = {9:"a4", 8:"a3", 11:"a5", 1:"letter", 5:"legal"}
STAGES = {"devices","probe","status","spool","binding","DEVMODE","CreateDC","GetDeviceCaps",
          "StartDoc","StartPage","StretchDIBits","EndPage","EndDoc","confirmation"}


class DriverError(Exception):
    """Only fixed phase names and numeric Windows codes may leave the child."""
    def __init__(self, stage, code=None, timeout=False):
        self.stage = stage if stage in STAGES else "spool"
        self.code = code if type(code) is int and 0 < code <= 0xffffffff else None
        self.timeout = timeout
        super().__init__(self.stage)


def require(ok):
    if not ok:
        raise ValueError("print.device")


def gdi_result(ok):
    if not ok:
        code = ct.get_last_error()
        if code:
            raise ct.WinError(code)
        raise ValueError("print.device")


def _devices():
    import win32print as wp
    return [p["pPrinterName"] for p in wp.EnumPrinters(6, None, 4)]


def info(handle):
    import win32print as wp
    p = wp.GetPrinter(handle,2)
    name, port, driver = p["pPrinterName"], p["pPortName"], p["pDriverName"]
    require(name and port and driver and not any(k in (name+" "+driver+" "+port).casefold()
            for k in ("pdf","onenote","xps document writer","fax","officebridge",
                      "redirected","portprompt:", "file:", "nul:", "microsoft print to")))
    require(not port.upper().startswith(("TS0", "RDP", "LPT", "COM1")) and "," not in port)
    return p, hashlib.sha256(json.dumps([name,port,driver,p["pPrintProcessor"]]).encode()).hexdigest()


def _probe(name):
    import win32print as wp
    import win32con as c
    h = wp.OpenPrinter(name)
    try:
        p, fingerprint = info(h)
        def cap(k):
            return wp.DeviceCapabilities(name,p["pPortName"],k)
        media = [PAPER[k] for k in cap(c.DC_PAPERS) if k in PAPER]
        resolutions = cap(c.DC_ENUMRESOLUTIONS)
        dpi = [d for d in (300,600) if any(x["xdpi"]==x["ydpi"]==d for x in resolutions)]
        require(media and dpi)
        return fingerprint,dict(media=list(dict.fromkeys(media)), dpi=dpi,
            color=["mono","color"] if cap(c.DC_COLORDEVICE)==1 else ["mono"],
            orientation=["portrait","landscape"] if cap(c.DC_ORIENTATION) in (90,270) else ["portrait"],
            copies=max(1,min(cap(c.DC_COPIES),9999)),
            sides=["simplex","long","short"] if cap(c.DC_DUPLEX)==1 else ["simplex"])
    finally:
        wp.ClosePrinter(h)


@contextmanager
def decode(file, size, dpi, maximum):
    from .pdf_sandbox import isolated
    with isolated() as (source, target):
        with source:
            source.write(json.dumps([dpi,maximum,size]).encode()+b"\n")
            while block := file.read(262144):
                source.write(block)
        line = target.readline(200001)
        if line == b"limit\n":
            raise OverflowError
        sizes = json.loads(line)
        require(isinstance(sizes,list) and 0<len(sizes)<=min(maximum,10000))
        for w,h in sizes:
            require(type(w) is type(h) is int and min(w,h)>0 and max(w,h)<=16000 and w*h<=80000000)
        yield sizes,target
        require(not target.read(1))


def devmode(handle, name, ticket, caps):
    import win32con as c
    native = ct.WinDLL("winspool.drv",use_last_error=True)
    h = ct.c_void_p(int(handle))
    n = native.DocumentPropertiesW(None,h,name,None,None,0)
    require(220<=n<=65536)
    buf = ct.create_string_buffer(n)
    require(native.DocumentPropertiesW(None,h,name,buf,None,2)==1)
    # DEVMODEW public fields from wingdi.h. Keep the driver-private tail intact.
    fields = {76:(c.DM_ORIENTATION,1+int(ticket["orientation"]=="landscape")),
              78:(c.DM_PAPERSIZE,next(k for k,v in PAPER.items() if v==ticket["media"])),
              90:(c.DM_PRINTQUALITY,ticket["dpi"]),96:(c.DM_YRESOLUTION,ticket["dpi"])}
    if caps["copies"]>1:
        fields[86]=(c.DM_COPIES,ticket["copies"])
    if "color" in caps["color"]:
        fields[92]=(c.DM_COLOR,1+int(ticket["color"]=="color"))
    if "long" in caps["sides"]:
        fields[94]=(c.DM_DUPLEX,("simplex","long","short").index(ticket["sides"])+1)
    flags=ct.c_uint32.from_buffer(buf,72)
    flags.value &= ~(c.DM_PAPERWIDTH|c.DM_PAPERLENGTH)
    for offset,(flag,value) in fields.items():
        flags.value |= flag
        ct.c_short.from_buffer(buf,offset).value=value
    require(native.DocumentPropertiesW(None,h,name,buf,buf,10)==1)
    for offset,(flag,value) in fields.items():
        require(flags.value & flag and ct.c_short.from_buffer(buf,offset).value==value)
    return buf


class Doc(ct.Structure):
    _fields_=[("size",ct.c_int),("title",ct.c_wchar_p),("output",ct.c_wchar_p),
              ("datatype",ct.c_wchar_p),("flags",ct.c_ulong)]


def _status(binding, number, title):
    """A recycled spool ID alone is never evidence about an OfficeBridge job."""
    import win32print as wp
    h = wp.OpenPrinter(binding["name"])
    try:
        require(info(h)[1] == binding["fingerprint"])
        row = wp.GetJob(h,number,1)
        require(row["JobId"] == number and row["pDocument"] == title)
        return int(row["Status"])
    finally:
        wp.ClosePrinter(h)


@contextmanager
def _device_context(binding, ticket, stage):
    import win32print as wp
    name=binding["name"]
    stage("probe")
    fp,caps=_probe(name)
    stage("binding")
    require(fp==binding["fingerprint"] and set(ticket)==set(caps))
    for k,v in ticket.items():
        require((type(v) is int and 1<=v<=caps[k]) if k=="copies" else v in caps[k])
    h=wp.OpenPrinter(name)
    dc=None
    g=ct.WinDLL("gdi32",use_last_error=True)
    g.CreateDCW.restype=ct.c_void_p
    try:
        require(info(h)[1]==fp)
        stage("DEVMODE")
        mode=devmode(h,name,ticket,caps)
        stage("CreateDC")
        dc=ct.c_void_p(g.CreateDCW("WINSPOOL",name,None,mode))
        gdi_result(dc)
        require(info(h)[1]==fp)
        stage("GetDeviceCaps")
        dw,dh=[g.GetDeviceCaps(dc,k) for k in (8,10)]
        require(min(dw,dh)>0 and all(g.GetDeviceCaps(dc,k)==ticket["dpi"] for k in (88,90)))
        yield g,dc,dw,dh
    finally:
        if dc:
            g.DeleteDC(dc)
        wp.ClosePrinter(h)


def _spool(binding, ticket, sizes, stream, title, permit, record, cancelled):
    with _device_context(binding,ticket,stream.stage) as (g,dc,dw,dh):
        di=Doc(ct.sizeof(Doc),title,None,None,0)
        permit(len(sizes))
        stream.stage("StartDoc")
        number=g.StartDocW(dc,ct.byref(di))
        gdi_result(number>0)
        try:
            record(number)
            _pages(g,dc,dw,dh,sizes,stream,cancelled)
        except BaseException:
            g.AbortDoc(dc)
            raise


def _pages(g,dc,dw,dh,sizes,stream,cancelled):
    for w,height in sizes:
        if cancelled():
            raise InterruptedError
        ratio=min(dw/w,dh/height)
        tw,th=round(w*ratio),round(height*ratio)
        stream.stage("StartPage")
        require(tw>0 and th>0)
        gdi_result(g.StartPage(dc)>0)
        stream.stage("StretchDIBits")
        for y in range(0,height,256):
            rows=min(256,height-y)
            data=stream.read(w*rows*4)
            require(len(data)==w*rows*4)
            bi=struct.pack("<IiiHHIIiiII",40,w,-rows,1,32,0,len(data),0,0,0,0)
            a,b=round(y*th/height),round((y+rows)*th/height)
            require(b>a)
            ct.set_last_error(0)
            gdi_result(g.StretchDIBits(dc,(dw-tw)//2,(dh-th)//2+a,tw,b-a,
                    0,0,w,rows,data,bi,0,0xCC0020) not in (0,-1))
        stream.stage("EndPage")
        gdi_result(g.EndPage(dc)>0)
    if cancelled():
        raise InterruptedError
    stream.stage("EndDoc")
    gdi_result(g.EndDoc(dc)>0)


# Driver code is allowed to see the selected queue and pixels only. The parent
# owns HTTPS, the ledger and the permission to start a document.
DRIVER_TIMEOUT = 60


def _send(pipe, *message):
    pipe.send_bytes(json.dumps(message).encode())


def _driver(pipe, op, args):
    def ask(action, value=None):
        _send(pipe,action,value)
        return json.loads(pipe.recv_bytes(128))

    class Bands:
        def stage(self, value):
            _send(pipe,"stage",value)
            ct.set_last_error(0)

        def read(self, size):
            _send(pipe,"band",size)
            return pipe.recv_bytes(size)

    with pipe:
        try:
            if op=="spool":
                binding,ticket,sizes,title=args
                result=_spool(binding,ticket,sizes,Bands(),title,
                              lambda n:ask("permit",n),lambda n:ask("record",n),
                              lambda:ask("cancelled"))
            else:
                result={"probe":_probe,"devices":_devices,"status":_status}[op](*args)
            _send(pipe,"done",result)
        except Exception as exc:
            _send(pipe,"error",getattr(exc,"winerror",None))


def _invoke(op,args,stream=None,permit=None,record=None,cancelled=None):
    import multiprocessing as mp
    ctx=mp.get_context("spawn")
    parent,child=ctx.Pipe()
    proc=ctx.Process(target=_driver,args=(child,op,args),daemon=True)
    with parent,child:
        proc.start()
        child.close()
        granted=started=False
        stage=op
        try:
            while True:
                if not parent.poll(DRIVER_TIMEOUT):
                    raise DriverError(stage,timeout=True)
                try:
                    action,value=json.loads(parent.recv_bytes(256*1024))
                except EOFError as exc:
                    raise DriverError(stage) from exc
                if action=="error":
                    raise DriverError(stage,value)
                if action=="done":
                    require(op!="spool" or started)
                    return value
                require(op=="spool")
                if action=="stage":
                    require(value in STAGES)
                    stage=value
                    continue
                if action=="band":
                    require(started and type(value) is int and 0<value<=16000*256*4)
                    block=stream.read(value)
                    require(len(block)==value)
                    parent.send_bytes(block)
                    continue
                if action=="permit":
                    require(not granted and value==len(args[2]))
                    permit(value)
                    granted=True
                    answer=True
                elif action=="record":
                    require(granted and not started and type(value) is int and value>0)
                    record(value)
                    started=True
                    answer=True
                elif action=="cancelled":
                    require(started)
                    answer=cancelled()
                else:
                    raise ValueError("print.device")
                parent.send_bytes(json.dumps(answer).encode())
        finally:
            parent.close()
            proc.join(.3)
            if proc.is_alive():
                proc.kill()
                proc.join(3)
            if not proc.is_alive():
                proc.close()


def devices():
    return _invoke("devices",())


def probe(name):
    return _invoke("probe",(name,))


def status(binding, number, title):
    return _invoke("status",(binding,number,title))


def spool(binding, ticket, sizes, stream, title, permit, record, cancelled):
    return _invoke("spool",(binding,ticket,sizes,title),stream,permit,record,cancelled)

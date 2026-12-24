# Author: Vagan Sarukhanov
# Company: Magnetoring LLC (Armenia)
# Email: vagan@magnetoring.am
# Date: 24.12.2026
"""Single-use PDF decoder. Only bounded pixels and geometry cross the pipe."""
import json
import math
import os
import sys


def restrict():
    import ctypes as c
    token = c.c_void_p()
    api = c.WinDLL("advapi32")
    if not api.OpenProcessToken(c.c_void_p(-1),8,c.byref(token)):
        raise PermissionError
    try:
        value, size = c.c_uint(), c.c_uint()
        if not api.GetTokenInformation(token,29,c.byref(value),4,c.byref(size)) or value.value!=1:
            raise PermissionError
    finally:
        c.WinDLL("kernel32").CloseHandle(token)


def run():
    import pypdfium2 as pdf
    import pypdfium2.raw as lib
    import msvcrt
    import ctypes as c
    # Windowed PyInstaller may leave sys.stdin and stdout unset.
    def pipe(stream, handle, mode):
        if stream is not None:
            return stream.buffer
        flags = os.O_BINARY | (os.O_RDONLY if mode == "rb" else os.O_WRONLY)
        return os.fdopen(msvcrt.open_osfhandle(int(c.WinDLL("kernel32").GetStdHandle(handle)), flags), mode)

    source = pipe(sys.stdin, -10, "rb")
    target = pipe(sys.stdout, -11, "wb")
    restrict()
    dpi, maximum, size = json.loads(source.readline(128))
    if dpi not in (300, 600) or not 1 <= size <= 1024**3:
        raise ValueError
    data = source.read(size)
    if len(data) != size:
        raise ValueError
    doc = pdf.PdfDocument(data)
    try:
        # Even a document with an empty password may restrict printing.
        if lib.FPDF_GetSecurityHandlerRevision(doc) >= 0:
            raise ValueError
        if not 0 < len(doc) <= min(maximum, 10000):
            target.write(b'limit\n')
            target.flush()
            return
        sizes = []
        pixels = 0
        for i in range(len(doc)):
            w,h = [math.ceil(x*dpi/72) for x in doc.get_page_size(i)]
            pixels += w*h
            if min(w,h) <= 0 or max(w,h)>16000 or w*h>80000000 or pixels>20_000_000_000:
                raise ValueError
            sizes.append((w,h))
        target.write(json.dumps(sizes).encode()+b'\n')
        target.flush()
        for i,(w,h) in enumerate(sizes):
            page = doc[i]
            try:
                for y in range(0,h,256):
                    rows = min(256,h-y)
                    bitmap = pdf.PdfBitmap.new_native(w,rows,lib.FPDFBitmap_BGRx)
                    try:
                        bitmap.fill_rect((255,255,255,255),0,0,w,rows)
                        lib.FPDF_RenderPageBitmap(bitmap,page,0,-y,w,h,0,lib.FPDF_PRINTING)
                        target.write(bitmap.buffer)
                    finally:
                        bitmap.close()
            finally:
                page.close()
        target.flush()
    finally:
        doc.close()


if __name__ == "__main__":
    run()

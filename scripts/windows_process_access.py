"""Read token elevation for diagnosis only; never elevate or change a process."""
import os


def elevation(process_id):
    result={'process_id':process_id,'query_ok':False,'elevated':None}
    if os.name!='nt' or type(process_id) is not int or process_id<=0:
        return result
    import ctypes
    from ctypes import wintypes as w
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    advapi=ctypes.WinDLL('advapi32',use_last_error=True)
    kernel.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];kernel.OpenProcess.restype=w.HANDLE
    kernel.CloseHandle.argtypes=[w.HANDLE];kernel.CloseHandle.restype=w.BOOL
    advapi.OpenProcessToken.argtypes=[w.HANDLE,w.DWORD,ctypes.POINTER(w.HANDLE)];advapi.OpenProcessToken.restype=w.BOOL
    advapi.GetTokenInformation.argtypes=[w.HANDLE,ctypes.c_int,ctypes.c_void_p,w.DWORD,ctypes.POINTER(w.DWORD)]
    advapi.GetTokenInformation.restype=w.BOOL
    process=kernel.OpenProcess(0x1000,False,process_id)
    if not process:return dict(result,error=ctypes.get_last_error(),phase='OpenProcess')
    token=w.HANDLE()
    try:
        if not advapi.OpenProcessToken(process,0x0008,ctypes.byref(token)):
            return dict(result,error=ctypes.get_last_error(),phase='OpenProcessToken')
        value=w.DWORD();needed=w.DWORD()
        if not advapi.GetTokenInformation(token,20,ctypes.byref(value),ctypes.sizeof(value),ctypes.byref(needed)):
            return dict(result,error=ctypes.get_last_error(),phase='GetTokenInformation')
        return dict(result,query_ok=True,elevated=bool(value.value))
    finally:
        if token:kernel.CloseHandle(token)
        kernel.CloseHandle(process)


def compare(process_id):
    current=elevation(os.getpid());target=elevation(process_id)
    mismatch=bool(current['query_ok'] and target['query_ok'] and current['elevated']!=target['elevated'])
    return {'caller':current,'target':target,'elevation_mismatch':mismatch,'settings_changed':False,
            'guidance':'Preserve documents; reopen the intended host normally at matching user permissions. Do not automatically elevate the AI client or change UAC.' if mismatch else None}


if __name__=='__main__':
    import json,sys
    print(json.dumps([compare(int(pid)) for pid in sys.argv[1:]],ensure_ascii=True,indent=2))

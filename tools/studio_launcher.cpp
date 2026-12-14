// No third-party packager: launch the private installed-runtime copy.
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <string>
int WINAPI wWinMain(HINSTANCE,HINSTANCE,PWSTR args,int){
    wchar_t file[32768]{};
    auto count=GetModuleFileNameW(nullptr,file,32768);
    if(!count||count>=32768)return 1;
    std::wstring root(file,count);root.resize(root.find_last_of(L"\\/"));
    const bool instant=std::wstring(args)==L"--instant-smoke";
    const bool smoke=std::wstring(args)==L"--smoke"||instant;
    const auto python=root+L"\\runtime\\"+(smoke?L"python.exe":L"pythonw.exe");
    const auto script=root+L"\\studio_boot.py";
#ifdef FORGE_SETUP
    const auto mode=smoke?L" --install-smoke":L" --install";
#else
    const auto mode=instant?L" --instant-smoke":smoke?L" --smoke":L"";
#endif
    std::wstring command=L"\""+python+L"\" -I \""+script+L"\""+mode;
    STARTUPINFOW si{};si.cb=sizeof(si);PROCESS_INFORMATION pi{};
    if(!CreateProcessW(python.c_str(),command.data(),nullptr,nullptr,FALSE,CREATE_NO_WINDOW,nullptr,root.c_str(),&si,&pi)){
        MessageBoxW(nullptr,L"Studio runtime could not start. Extract the complete ZIP.",L"SkellForge Studio",MB_ICONERROR);return 2;
    }
    CloseHandle(pi.hThread);
    if(!smoke){CloseHandle(pi.hProcess);return 0;}
    const auto wait=WaitForSingleObject(pi.hProcess,240000);
    DWORD code=3;
    if(wait==WAIT_OBJECT_0)GetExitCodeProcess(pi.hProcess,&code);
    else TerminateProcess(pi.hProcess,3);
    CloseHandle(pi.hProcess);return static_cast<int>(code);
}

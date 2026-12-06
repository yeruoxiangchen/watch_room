Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
!include "LogicLib.nsh"
!include "x64.nsh"
!define EdgeKey "Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
Name "同映 · 校园观影"
OutFile "${PACKAGE}/WatchRoom-Setup-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\WatchRoom"
ShowInstDetails show
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

; Windows closes this handle when the installer exits, including cancellation.
Var InstallationLease
!macro LockInstallation
  CreateDirectory "$LOCALAPPDATA\WatchRoom"
  System::Call 'kernel32::CreateFileW(w "$LOCALAPPDATA\WatchRoom\installation.lock", i 0xC0000000, i 0, p 0, i 4, i 0x80, p 0) p .r0'
  StrCpy $InstallationLease $0
  ${If} $InstallationLease == -1
    MessageBox MB_ICONEXCLAMATION|MB_OK "请先关闭同映和其他安装窗口，再重新运行。" /SD IDOK
    Abort
  ${EndIf}
!macroend

Function un.onInit
  !insertmacro LockInstallation
FunctionEnd

Function .onInit
  ${IfNot} ${RunningX64}
    MessageBox MB_ICONSTOP "此安装包需要 64 位 Windows。"
    Abort
  ${EndIf}
  !insertmacro LockInstallation
  SetRegView 32
  ReadRegDWORD $0 HKLM "SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full" "Release"
  ${If} $0 < 528040
    MessageBox MB_ICONSTOP ".NET Framework 4.8 是必需组件，请安装后重新运行。"
    ExecShell "open" "https://dotnet.microsoft.com/download/dotnet-framework/net48"
    Abort
  ${EndIf}
  ReadRegStr $0 HKLM "${EdgeKey}" "pv"
  ReadRegStr $1 HKCU "${EdgeKey}" "pv"
  ${If} $0 == "0.0.0.0"
    StrCpy $0 ""
  ${EndIf}
  ${If} $1 == "0.0.0.0"
    StrCpy $1 ""
  ${EndIf}
  ${If} $0 == ""
  ${AndIf} $1 == ""
    MessageBox MB_YESNO|MB_ICONQUESTION "缺少 WebView2。现在打开微软官方下载页面？" IDNO +2
    ExecShell "open" "https://developer.microsoft.com/microsoft-edge/webview2/"
  ${EndIf}
FunctionEnd

Section "同映 Windows 客户端" Main
  SectionIn RO
  SetOutPath "$INSTDIR"
  File "${PACKAGE}/WatchRoom.exe"
  File "check-processes.ps1"
  File "${PACKAGE}/Microsoft.Web.WebView2.Core.dll"
  File "${PACKAGE}/Microsoft.Web.WebView2.WinForms.dll"
  File "${PACKAGE}/WebView2Loader.dll"
  File "${PACKAGE}/LICENSE.txt"
  File "${PACKAGE}/NOTICE.txt"
  File "${PACKAGE}/WatchRoomCampus.cer"
  WriteRegStr HKCU "Software\Classes\watchroom" "" "URL:WatchRoom Invitation"
  WriteRegStr HKCU "Software\Classes\watchroom" "URL Protocol" ""
  WriteRegStr HKCU "Software\Classes\watchroom\shell\open\command" "" '"$INSTDIR\WatchRoom.exe" "%1"'
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WatchRoom" "DisplayVersion" "1.3"
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WatchRoom" "DisplayName" "同映 · 校园观影"
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WatchRoom" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  CreateShortcut "$SMPROGRAMS\同映.lnk" "$INSTDIR\WatchRoom.exe"
SectionEnd
Section /o "为当前用户信任此校园观影服务的证书" Trust
  nsExec::ExecToLog '"$SYSDIR\certutil.exe" -user -addstore Root "$INSTDIR\WatchRoomCampus.cer"'
  Pop $0
  StrCmp $0 "0" +2
  MessageBox MB_ICONEXCLAMATION "证书未导入。请先信任校园观影证书再连接服务。"
SectionEnd
Section "Uninstall"
  Delete "$SMPROGRAMS\同映.lnk"
  DeleteRegKey HKCU "Software\Classes\watchroom"
  DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\WatchRoom"
  Delete "$INSTDIR\WatchRoom.exe"
  Delete "$INSTDIR\check-processes.ps1"
  Delete "$INSTDIR\Microsoft.Web.WebView2.Core.dll"
  Delete "$INSTDIR\Microsoft.Web.WebView2.WinForms.dll"
  Delete "$INSTDIR\WebView2Loader.dll"
  Delete "$INSTDIR\WatchRoomCampus.cer"
  Delete "$INSTDIR\NOTICE.txt"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd

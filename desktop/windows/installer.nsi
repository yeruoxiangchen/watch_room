Unicode true
RequestExecutionLevel user
!include "MUI2.nsh"
Name "同映 · 校园观影"
OutFile "${PACKAGE}/WatchRoom-Setup-x64.exe"
InstallDir "$LOCALAPPDATA\Programs\WatchRoom"
ShowInstDetails show
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"

Section "同映 Windows 客户端" Main
  SectionIn RO
  SetOutPath "$INSTDIR"
  File "${PACKAGE}/WatchRoom.exe"
  File "${PACKAGE}/Microsoft.Web.WebView2.Core.dll"
  File "${PACKAGE}/Microsoft.Web.WebView2.WinForms.dll"
  File "${PACKAGE}/WebView2Loader.dll"
  File "${PACKAGE}/LICENSE.txt"
  File "${PACKAGE}/NOTICE.txt"
  File "${PACKAGE}/WatchRoomCampus.cer"
  WriteRegStr HKCU "Software\Classes\watchroom" "" "URL:WatchRoom Invitation"
  WriteRegStr HKCU "Software\Classes\watchroom" "URL Protocol" ""
  WriteRegStr HKCU "Software\Classes\watchroom\shell\open\command" "" '"$INSTDIR\WatchRoom.exe" "%1"'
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
  Delete "$INSTDIR\Microsoft.Web.WebView2.Core.dll"
  Delete "$INSTDIR\Microsoft.Web.WebView2.WinForms.dll"
  Delete "$INSTDIR\WebView2Loader.dll"
  Delete "$INSTDIR\WatchRoomCampus.cer"
  Delete "$INSTDIR\NOTICE.txt"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
SectionEnd

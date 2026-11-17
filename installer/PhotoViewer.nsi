; PhotoViewer per-user installer
; Build with installer/build-installer.ps1

Unicode true
SetCompressor /SOLID lzma
SetCompressorDictSize 64
SetDatablockOptimize on
CRCCheck on
XPStyle on
RequestExecutionLevel user

!define APP_NAME "PhotoViewer"
!define APP_VERSION "1.0.0"
!define APP_PUBLISHER "fodangithub"
!define PROGID "PhotoViewer.Image.1"
!define APP_REG_KEY "Software\PhotoViewer"
!define UNINSTALL_KEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\PhotoViewer"
!define APP_PATHS_KEY "Software\Microsoft\Windows\CurrentVersion\App Paths\PhotoViewer.exe"
!define CAPABILITIES_KEY "Software\Clients\Media\PhotoViewer\Capabilities"

!define MUI_ICON "..\PhotoViewer\app.ico"
!define MUI_UNICON "..\PhotoViewer\app.ico"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TEXT "This will install PhotoViewer for the current user. No administrator rights are required. The installer can register image file associations and open Windows Default Apps for confirmation."
!define MUI_FINISHPAGE_TITLE "PhotoViewer installed"
!define MUI_FINISHPAGE_TEXT "PhotoViewer is installed. If you selected the default-viewer option, Windows Default Apps was opened; choose PhotoViewer and confirm the formats you want. Windows 10/11 does not allow installers to force default-app choices."
!define MUI_FINISHPAGE_RUN "$INSTDIR\PhotoViewer.exe"
!define MUI_FINISHPAGE_RUN_TEXT "Launch PhotoViewer"
!define MUI_FINISHPAGE_NOREBOOTSUPPORT

!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "WinVer.nsh"
!include "x64.nsh"

Name "${APP_NAME} ${APP_VERSION}"
Caption "${APP_NAME} ${APP_VERSION} Setup"
OutFile "dist\PhotoViewerSetup-${APP_VERSION}.exe"
InstallDir "$LOCALAPPDATA\Programs\PhotoViewer"
BrandingText "${APP_NAME} installer"
ShowInstDetails show
ShowUninstDetails show

VIProductVersion "1.0.0.0"
VIFileVersion "1.0.0.0"
VIAddVersionKey /LANG=1033 "ProductName" "${APP_NAME}"
VIAddVersionKey /LANG=1033 "CompanyName" "${APP_PUBLISHER}"
VIAddVersionKey /LANG=1033 "FileDescription" "${APP_NAME} Setup"
VIAddVersionKey /LANG=1033 "FileVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${APP_VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "Copyright (c) 2026 ${APP_PUBLISHER}"

Var OptionsDialog
Var RegisterCheckBox
Var DefaultCheckBox
Var RegisterAssociations
Var SetDefaultViewer
Var Params
Var OptionValue
Var UninstallPath

; ---- Extension helpers -------------------------------------------------

!macro AddOpenWith EXT
  WriteRegStr HKCU "Software\Classes\${EXT}\OpenWithProgids" "${PROGID}" ""
  WriteRegStr HKCU "${CAPABILITIES_KEY}\FileAssociations" "${EXT}" "${PROGID}"
  WriteRegStr HKCU "Software\Classes\Applications\PhotoViewer.exe\SupportedTypes" "${EXT}" ""
!macroend

!macro SetDefaultFor EXT
  WriteRegStr HKCU "Software\Classes\${EXT}" "" "${PROGID}"
!macroend

!macro SavePreviousDefault EXT
  ReadRegStr $0 HKCU "Software\Classes\${EXT}" ""
  ${If} $0 != ""
    ${If} $0 != "${PROGID}"
      WriteRegStr HKCU "${APP_REG_KEY}\PreviousAssociations" "${EXT}" "$0"
    ${Else}
      DeleteRegValue HKCU "${APP_REG_KEY}\PreviousAssociations" "${EXT}"
    ${EndIf}
  ${Else}
    DeleteRegValue HKCU "${APP_REG_KEY}\PreviousAssociations" "${EXT}"
  ${EndIf}
!macroend

!macro RemoveAssociation EXT
  DeleteRegValue HKCU "Software\Classes\${EXT}\OpenWithProgids" "${PROGID}"
  DeleteRegKey /ifempty HKCU "Software\Classes\${EXT}\OpenWithProgids"

  ; Restore the pre-install default only if the user has not since chosen
  ; another app. Never restore our own ProgID.
  ReadRegStr $1 HKCU "Software\Classes\${EXT}" ""
  ${If} $1 == "${PROGID}"
    ReadRegStr $0 HKCU "${APP_REG_KEY}\PreviousAssociations" "${EXT}"
    ${If} $0 != ""
      ${If} $0 != "${PROGID}"
        WriteRegStr HKCU "Software\Classes\${EXT}" "" "$0"
      ${Else}
        DeleteRegValue HKCU "Software\Classes\${EXT}" ""
      ${EndIf}
    ${Else}
      DeleteRegValue HKCU "Software\Classes\${EXT}" ""
    ${EndIf}
  ${EndIf}
  DeleteRegValue HKCU "${APP_REG_KEY}\PreviousAssociations" "${EXT}"
!macroend

!macro ForEachExtension ACTION
  !insertmacro ${ACTION} ".heic"
  !insertmacro ${ACTION} ".heif"
  !insertmacro ${ACTION} ".avif"
  !insertmacro ${ACTION} ".hif"
  !insertmacro ${ACTION} ".jpg"
  !insertmacro ${ACTION} ".jpeg"
  !insertmacro ${ACTION} ".jpe"
  !insertmacro ${ACTION} ".jfif"
  !insertmacro ${ACTION} ".png"
  !insertmacro ${ACTION} ".bmp"
  !insertmacro ${ACTION} ".gif"
  !insertmacro ${ACTION} ".tif"
  !insertmacro ${ACTION} ".tiff"
  !insertmacro ${ACTION} ".webp"
  !insertmacro ${ACTION} ".ico"
  !insertmacro ${ACTION} ".wdp"
  !insertmacro ${ACTION} ".jxr"
  !insertmacro ${ACTION} ".hdp"
!macroend

; ---- Init / options -----------------------------------------------------

Function .onInit
  SetShellVarContext current
  ${If} ${RunningX64}
    SetRegView 64
  ${EndIf}

  StrCpy $RegisterAssociations 1
  StrCpy $SetDefaultViewer 1

  ${GetParameters} $Params
  ClearErrors
  ${GetOptions} $Params "/NOASSOC" $OptionValue
  IfErrors no_noassoc 0
    StrCpy $RegisterAssociations 0
    StrCpy $SetDefaultViewer 0
  no_noassoc:
  ClearErrors
  ${GetOptions} $Params "/NODEFAULT" $OptionValue
  IfErrors no_nodefault 0
    StrCpy $SetDefaultViewer 0
  no_nodefault:
FunctionEnd

Function un.onInit
  SetShellVarContext current
  ${If} ${RunningX64}
    SetRegView 64
  ${EndIf}
  ReadRegStr $UninstallPath HKCU "${APP_REG_KEY}" "InstallDir"
  ${If} $UninstallPath != ""
    StrCpy $INSTDIR $UninstallPath
  ${EndIf}
FunctionEnd

Function OptionsPage
  nsDialogs::Create 1018
  Pop $OptionsDialog
  ${If} $OptionsDialog == error
    Abort
  ${EndIf}

  ${NSD_CreateLabel} 0 0 100% 34u "Choose how PhotoViewer integrates with Windows. It installs under your user profile and does not require administrator rights."
  Pop $0
  ${NSD_CreateCheckBox} 0 46u 100% 12u "&Register PhotoViewer for all supported image formats (Open With menu)"
  Pop $RegisterCheckBox
  ${NSD_SetState} $RegisterCheckBox $RegisterAssociations
  ${NSD_CreateCheckBox} 0 64u 100% 12u "&Open Windows Default Apps so PhotoViewer can be chosen as the default viewer"
  Pop $DefaultCheckBox
  ${NSD_SetState} $DefaultCheckBox $SetDefaultViewer
  ${NSD_CreateLabel} 0 88u 100% 46u "Windows 10/11 protects default-app choices. This option registers the associations, then opens Default Apps where the user must confirm PhotoViewer and the desired formats."
  Pop $0

  nsDialogs::Show
FunctionEnd

Function OptionsPageLeave
  ${NSD_GetState} $RegisterCheckBox $RegisterAssociations
  ${NSD_GetState} $DefaultCheckBox $SetDefaultViewer
  ${If} $SetDefaultViewer == 1
    StrCpy $RegisterAssociations 1
  ${EndIf}
FunctionEnd

; ---- Association registration ------------------------------------------

Function RegisterAssociations
  WriteRegStr HKCU "Software\Classes\${PROGID}" "" "PhotoViewer Image"
  WriteRegStr HKCU "Software\Classes\${PROGID}" "FriendlyTypeName" "PhotoViewer Image"
  WriteRegStr HKCU "Software\Classes\${PROGID}\DefaultIcon" "" '"$INSTDIR\PhotoViewer.exe",0'
  WriteRegStr HKCU "Software\Classes\${PROGID}\shell\open\command" "" '"$INSTDIR\PhotoViewer.exe" "%1"'

  WriteRegStr HKCU "Software\Classes\Applications\PhotoViewer.exe" "FriendlyAppName" "${APP_NAME}"
  WriteRegStr HKCU "Software\Classes\Applications\PhotoViewer.exe\shell\open\command" "" '"$INSTDIR\PhotoViewer.exe" "%1"'

  WriteRegStr HKCU "Software\Clients\Media\PhotoViewer\shell\open\command" "" '"$INSTDIR\PhotoViewer.exe" "%1"'
  WriteRegStr HKCU "${CAPABILITIES_KEY}" "ApplicationName" "${APP_NAME}"
  WriteRegStr HKCU "${CAPABILITIES_KEY}" "ApplicationDescription" "HEIC/HEIF/AVIF and standard image viewer"
  WriteRegStr HKCU "${CAPABILITIES_KEY}" "ApplicationIcon" '"$INSTDIR\PhotoViewer.exe",0'
  WriteRegStr HKCU "Software\RegisteredApplications" "${APP_NAME}" "${CAPABILITIES_KEY}"

  !insertmacro ForEachExtension AddOpenWith
FunctionEnd

Function SetDefaultAssociations
  !insertmacro ForEachExtension SavePreviousDefault
  !insertmacro ForEachExtension SetDefaultFor
FunctionEnd

; ---- Pages ---------------------------------------------------------------

!insertmacro MUI_PAGE_WELCOME
Page custom OptionsPage OptionsPageLeave
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "English"

; ---- Install -------------------------------------------------------------

Section "Install" SEC_INSTALL
  SectionIn RO
  SetShellVarContext current
  ${If} ${RunningX64}
    SetRegView 64
  ${EndIf}

  ${If} $SetDefaultViewer == 1
    StrCpy $RegisterAssociations 1
  ${EndIf}

  SetOutPath "$INSTDIR"
  SetOverwrite on
  File /r "..\publish\*.*"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  CreateDirectory "$SMPROGRAMS\PhotoViewer"
  CreateShortCut "$SMPROGRAMS\PhotoViewer\PhotoViewer.lnk" "$INSTDIR\PhotoViewer.exe" "" "$INSTDIR\PhotoViewer.exe" 0
  CreateShortCut "$SMPROGRAMS\PhotoViewer\Uninstall.lnk" "$INSTDIR\Uninstall.exe"

  WriteRegStr HKCU "${APP_PATHS_KEY}" "" "$INSTDIR\PhotoViewer.exe"
  WriteRegStr HKCU "${APP_PATHS_KEY}" "Path" "$INSTDIR"

  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayName" "${APP_NAME}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayVersion" "${APP_VERSION}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "Publisher" "${APP_PUBLISHER}"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "DisplayIcon" '"$INSTDIR\PhotoViewer.exe",0'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegStr HKCU "${UNINSTALL_KEY}" "HelpLink" "https://github.com/fodangithub/fuck-heic"
  WriteRegStr HKCU "${UNINSTALL_KEY}" "URLInfoAbout" "https://github.com/fodangithub/fuck-heic"
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoModify" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "NoRepair" 1
  WriteRegDWORD HKCU "${UNINSTALL_KEY}" "EstimatedSize" 164000

  WriteRegStr HKCU "${APP_REG_KEY}" "InstallDir" "$INSTDIR"
  WriteRegStr HKCU "${APP_REG_KEY}" "Version" "${APP_VERSION}"

  ${If} $RegisterAssociations == 1
    Call RegisterAssociations
    WriteRegDWORD HKCU "${APP_REG_KEY}" "AssociationsRegistered" 1
  ${Else}
    WriteRegDWORD HKCU "${APP_REG_KEY}" "AssociationsRegistered" 0
  ${EndIf}

  ${If} $SetDefaultViewer == 1
    Call SetDefaultAssociations
  ${EndIf}

  ${If} $RegisterAssociations == 1
    System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0x0000, p 0, p 0)'
  ${EndIf}

  IfSilent skip_default_ui 0
    ${If} $SetDefaultViewer == 1
      MessageBox MB_OK|MB_ICONINFORMATION "PhotoViewer was registered for supported image formats. Windows will now open Default Apps. Select PhotoViewer and confirm the formats you want it to open by default; Windows requires this user confirmation."
      ${If} ${AtLeastWin10}
        ExecShell "open" "ms-settings:defaultapps"
      ${Else}
        ExecShell "open" "$WINDIR\System32\control.exe" "/name Microsoft.DefaultPrograms /page pageDefaultProgram" SW_SHOWNORMAL
      ${EndIf}
    ${EndIf}
  skip_default_ui:
SectionEnd

; ---- Uninstall -----------------------------------------------------------

Section "Uninstall" SEC_UNINSTALL
  SetShellVarContext current
  ${If} ${RunningX64}
    SetRegView 64
  ${EndIf}

  IfFileExists "$INSTDIR\PhotoViewer.exe" safe_delete 0
    IfSilent silent_refuse 0
    MessageBox MB_OK|MB_ICONSTOP "PhotoViewer.exe was not found in $INSTDIR. Uninstall cancelled to avoid deleting an unexpected folder."
  silent_refuse:
    Abort
  safe_delete:

  Delete "$SMPROGRAMS\PhotoViewer\PhotoViewer.lnk"
  Delete "$SMPROGRAMS\PhotoViewer\Uninstall.lnk"
  RMDir "$SMPROGRAMS\PhotoViewer"

  !insertmacro ForEachExtension RemoveAssociation
  DeleteRegKey /ifempty HKCU "${APP_REG_KEY}\PreviousAssociations"
  DeleteRegKey HKCU "Software\Classes\${PROGID}"
  DeleteRegKey HKCU "Software\Classes\Applications\PhotoViewer.exe"
  DeleteRegKey HKCU "Software\Clients\Media\PhotoViewer"
  DeleteRegValue HKCU "Software\RegisteredApplications" "${APP_NAME}"
  DeleteRegKey HKCU "${APP_PATHS_KEY}"
  DeleteRegKey HKCU "${UNINSTALL_KEY}"
  DeleteRegKey HKCU "${APP_REG_KEY}"

  System::Call 'shell32::SHChangeNotify(i 0x08000000, i 0x0000, p 0, p 0)'
  RMDir /r "$INSTDIR"
SectionEnd

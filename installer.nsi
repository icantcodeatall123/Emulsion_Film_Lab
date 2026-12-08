!define APPNAME "Emulsion Film Lab"
!define COMPANYNAME "Emulsion Film Lab"
!define DESCRIPTION "Professional Film Negative Processing"

!ifndef VERSION
    !define VERSION "1.0.0"
!endif

!ifndef OUTFILE
    !define OUTFILE "EmulsionFilmLab-Setup.exe"
!endif

!include "MUI2.nsh"

!define MUI_ICON "media\icons\icon.ico"
!define MUI_UNICON "media\icons\icon.ico"

Name "${APPNAME}"
OutFile "dist\${OUTFILE}"
# Per user, so the app can install its own updates without an administrator prompt.
InstallDir "$LOCALAPPDATA\Programs\${APPNAME}"
# An upgrade must land on top of the existing install, wherever the user put it.
InstallDirRegKey HKCU "Software\${APPNAME}" "InstallDir"
RequestExecutionLevel user

!insertmacro MUI_PAGE_WELCOME
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_COMPONENTS
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_RUN "$INSTDIR\EmulsionFilmLab.exe"
!insertmacro MUI_PAGE_FINISH

!insertmacro MUI_UNPAGE_WELCOME
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH

!insertmacro MUI_LANGUAGE "English"

Section "!${APPNAME}" SecApp
    SectionIn RO
    SetOutPath "$INSTDIR"
    File /r "dist\EmulsionFilmLab\*.*"

    WriteUninstaller "$INSTDIR\uninstall.exe"

    WriteRegStr HKCU "Software\${APPNAME}" "InstallDir" "$INSTDIR"

    # Registry info for Add/Remove Programs
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayName" "${APPNAME}"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "UninstallString" "$\"$INSTDIR\uninstall.exe$\""
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayIcon" "$\"$INSTDIR\EmulsionFilmLab.exe$\""
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "Publisher" "${COMPANYNAME}"
    WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}" "DisplayVersion" "${VERSION}"

    CreateShortcut "$SMPROGRAMS\${APPNAME}.lnk" "$INSTDIR\EmulsionFilmLab.exe" "" "$INSTDIR\EmulsionFilmLab.exe" 0
SectionEnd

# Off unless the user ticks it on the Components page.
Section /o "Desktop Shortcut" SecDesktop
    CreateShortcut "$DESKTOP\${APPNAME}.lnk" "$INSTDIR\EmulsionFilmLab.exe" "" "$INSTDIR\EmulsionFilmLab.exe" 0
SectionEnd

Section "Uninstall"
    Delete "$SMPROGRAMS\${APPNAME}.lnk"
    Delete "$DESKTOP\${APPNAME}.lnk"
    DeleteRegKey HKCU "Software\Microsoft\Windows\CurrentVersion\Uninstall\${APPNAME}"
    DeleteRegKey HKCU "Software\${APPNAME}"
    RMDir /r "$INSTDIR"
SectionEnd

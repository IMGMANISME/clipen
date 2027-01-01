; The Windows installer: for this user only, so no administrator is asked for. Built by build.mjs.
;
; Two layouts. Where it always was: the program in %LOCALAPPDATA%\Programs\ClipenApp and its data, with the speech
; models, in %LOCALAPPDATA%\ClipenApp. In a place the person picks: <place>\ClipenApp\Program and ...\Data, and the
; file data-beside in Program tells the app so (app/places.cjs). MARK in that ClipenApp folder says it is ours.
Unicode true
!ifdef QUICK
  SetCompressor zlib
!else
  SetCompressor /SOLID lzma
!endif
RequestExecutionLevel user
ManifestDPIAware true

!include "MUI2.nsh"
!include "FileFunc.nsh"
!include "LogicLib.nsh"

!define APPKEY "Software\Microsoft\Windows\CurrentVersion\Uninstall\ClipenApp"
!define EXE "ClipenApp.exe"
!define MARK "Clipen app.txt"

Name "Clipen"
OutFile "${OUTPUT}"
InstallDir "$LOCALAPPDATA\Programs\ClipenApp"
AllowRootDirInstall true ; D:\ is a fine answer: a folder is made in it.
BrandingText "Clipen ${VERSION}"
!ifdef SIGN
  ; build.mjs gives a command that signs one file. The installer is signed there, once it is whole.
  !uninstfinalize '${SIGN} "%1"' = 0
!endif

Var Usual  ; Where it is installed unless the person picks another place.
Var Place  ; What the page shows: $Usual, or the ClipenApp folder in the place picked.
Var Before ; The folder of the program installed now, if any.
Var Data
Var Updating ; "yes" when Clipen started this to replace itself: it is closing right now, and is opened again after.

!define MUI_ICON "${ICON}"
!define MUI_UNICON "${ICON}"
!define MUI_FINISHPAGE_RUN "$INSTDIR\${EXE}"
!define MUI_FINISHPAGE_RUN_TEXT "$(OpenIt)"
!define MUI_PAGE_HEADER_TEXT "$(PlaceHead)"
!define MUI_PAGE_HEADER_SUBTEXT "$(PlaceSub)"
!define MUI_DIRECTORYPAGE_TEXT_TOP "$(PlaceTop)"
!define MUI_DIRECTORYPAGE_TEXT_DESTINATION "$(PlaceLabel)"
!define MUI_DIRECTORYPAGE_VARIABLE $Place
!define MUI_DIRECTORYPAGE_VERIFYONLEAVE ; LeavePlace says what is wrong, instead of a button that stays grey.
!define MUI_PAGE_CUSTOMFUNCTION_LEAVE LeavePlace
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
; Whoever uses Windows in Chinese reads Chinese, everyone else English.
!insertmacro MUI_LANGUAGE "English"
!insertmacro MUI_LANGUAGE "TradChinese"
!macro Text NAME CHINESE ENGLISH
  LangString ${NAME} ${LANG_TRADCHINESE} "${CHINESE}"
  LangString ${NAME} ${LANG_ENGLISH} "${ENGLISH}"
!macroend
!insertmacro Text OpenIt "開啟 Clipen" \
  "Open Clipen"
!insertmacro Text PlaceHead "選擇安裝位置" \
  "Choose where to install"
!insertmacro Text PlaceSub "語音模型也會放在同一個地方。" \
  "The speech models are kept in the same place."
!insertmacro Text PlaceTop "想裝在別的磁碟，按「瀏覽」選一個位置，例如 D 槽。Clipen 會在裡面放一個 ClipenApp 資料夾。$\r$\n$\r$\n之後還會下載語音模型，請先留約 10 GB。作品放在哪裡，之後在 Clipen 裡面選。" \
  "To install on another disk, press Browse and pick a place, such as drive D. Clipen puts a ClipenApp folder in it.$\r$\n$\r$\nSpeech models are downloaded later, so keep about 10 GB free. Where projects are kept is chosen in Clipen itself."
!insertmacro Text PlaceLabel "安裝位置" \
  "Install in"
!insertmacro Text StillOpen "Clipen 還開著。請先關掉它，再按「重試」。" \
  "Clipen is still open. Close it, then press Retry."
!insertmacro Text NoRoom "這顆磁碟的空間不夠。清出空間，或選別的磁碟。" \
  "There is not enough room on this disk. Free some space, or choose another disk."
!insertmacro Text NotLocal "請選這台電腦上的磁碟，例如 D 槽。" \
  "Choose a disk on this computer, such as drive D."
!insertmacro Text NoDisk "找不到 $2 槽。請接上那顆磁碟再按「安裝」，或選別的位置。" \
  "Drive $2 was not found. Connect it and press Install again, or choose another place."
!insertmacro Text BadFormat "這顆磁碟的格式是 $3，不能安裝 Clipen，但可以放作品。請選別的磁碟安裝，打開後再把作品換到這裡。" \
  "This disk is formatted as $3. Clipen cannot be installed on it, but it can hold your projects. Install on another disk, then move the projects here from Clipen."
!insertmacro Text TooLong "這個位置的路徑太長了。請選短一點的，例如直接選 D 槽。" \
  "The path of this place is too long. Choose a shorter one, such as drive D itself."
!insertmacro Text Elsewhere "Clipen 已經裝在 $Before。$\r$\n$\r$\n要換位置，請先到 Windows 的「設定」>「應用程式」移除 Clipen，再安裝一次。作品會留著。" \
  "Clipen is already installed in $Before.$\r$\n$\r$\nTo move it, remove Clipen in Windows Settings > Apps first, then install it again. Your projects stay."
!insertmacro Text NotEmpty "$Place 裡面已經有別的東西。請選別的位置。" \
  "There are already other things in $Place. Choose another place."
!insertmacro Text ReadOnly "這個位置不能寫入。請選別的資料夾。" \
  "This place cannot be written to. Choose another folder."
!insertmacro Text MarkText "這個資料夾是 Clipen app 用的。移除 Clipen 時，裡面的 Program 和 Data 會一起刪掉。" \
  "This folder belongs to the Clipen app. Program and Data in it are deleted when Clipen is removed."
!insertmacro Text AlsoData "語音模型和其他下載的東西也一起刪掉嗎？$\r$\n$\r$\n你的作品會留著。" \
  "Delete the speech models and everything else Clipen downloaded too?$\r$\n$\r$\nYour projects stay."

VIProductVersion "${NUMBERS}"
VIAddVersionKey /LANG=1028 "ProductName" "Clipen"
VIAddVersionKey /LANG=1028 "FileDescription" "Clipen Setup"
VIAddVersionKey /LANG=1028 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1028 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1028 "LegalCopyright" "MIT License"
VIAddVersionKey /LANG=1033 "ProductName" "Clipen"
VIAddVersionKey /LANG=1033 "FileDescription" "Clipen Setup"
VIAddVersionKey /LANG=1033 "FileVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "ProductVersion" "${VERSION}"
VIAddVersionKey /LANG=1033 "LegalCopyright" "MIT License"

; A running program's file cannot be opened for writing: ask for Clipen to be closed instead of half replacing it.
!macro WaitUntilClosed
  StrCpy $1 0
  ${DoWhile} ${FileExists} "$INSTDIR\${EXE}"
    ClearErrors
    FileOpen $0 "$INSTDIR\${EXE}" a
    ${IfNot} ${Errors}
      FileClose $0
      ${ExitDo}
    ${EndIf}
    ${If} $Updating == yes
    ${AndIf} $1 < 240 ; Two minutes: the workbench puts its work away first.
      IntOp $1 $1 + 1
      Sleep 500
      ${Continue}
    ${EndIf}
    MessageBox MB_RETRYCANCEL|MB_ICONEXCLAMATION "$(StillOpen)" /SD IDCANCEL IDRETRY +2
    Abort
  ${Loop}
!macroend

Function .onInit
  StrCpy $Usual "$LOCALAPPDATA\Programs\ClipenApp"
  StrCpy $Place $Usual
  ; An update stays where Clipen is.
  ReadRegStr $Before HKCU "${APPKEY}" "InstallLocation"
  ${If} $Before != ""
  ${AndIf} $Before != $Usual
    ${GetParent} $Before $Place
  ${EndIf}
  ; /PLACE=folder with /S installs there without the page.
  ${GetParameters} $0
  ClearErrors
  ${GetOptions} $0 "/PLACE=" $1
  ${IfNot} ${Errors}
    StrCpy $Place $1
  ${EndIf}
  ClearErrors
  ${GetOptions} $0 "/UPDATE" $1
  ${IfNot} ${Errors}
    StrCpy $Updating yes
  ${EndIf}
  ${If} ${Silent}
    Call CheckPlace
    ${If} $0 != ""
      SetErrorLevel 2
      Abort
    ${EndIf}
  ${EndIf}
FunctionEnd

Function LeavePlace
  GetInstDirError $6
  Call CheckPlace
  ${If} $0 == ""
  ${AndIf} $6 = 2
    StrCpy $0 "$(NoRoom)"
  ${EndIf}
  ${If} $0 != ""
    MessageBox MB_OK|MB_ICONEXCLAMATION $0
    Abort
  ${EndIf}
FunctionEnd

; From $Place: $INSTDIR and $Data, or in $0 why Clipen cannot go there.
Function CheckPlace
  StrCpy $0 ""
  ${Do}
    StrCpy $1 $Place 1 -1
    ${If} $1 != "\"
      ${ExitDo}
    ${EndIf}
    StrCpy $Place $Place -1
  ${Loop}
  ${If} $Place == $Usual
    StrCpy $INSTDIR $Usual
    StrCpy $Data "$LOCALAPPDATA\ClipenApp"
  ${Else}
    StrCpy $1 $Place 1 1
    ${If} $1 != ":"
      StrCpy $0 "$(NotLocal)"
      Return
    ${EndIf}
    ${GetFileName} $Place $1
    ${If} $1 != "ClipenApp"
      StrCpy $Place "$Place\ClipenApp"
    ${EndIf}
    StrCpy $INSTDIR "$Place\Program"
    StrCpy $Data "$Place\Data"
    StrCpy $2 $Place 3
    System::Call 'kernel32::GetVolumeInformationW(w r2, w .r5, i ${NSIS_MAX_STRLEN}, i 0, i 0, i 0, w .r3, i ${NSIS_MAX_STRLEN}) i .r4'
    ${If} $4 = 0
      StrCpy $2 $Place 1
      StrCpy $0 "$(NoDisk)"
      Return
    ${EndIf}
    ; Clipen keeps the AI inside its own folder with permissions these formats do not have.
    ${If} $3 == "FAT"
    ${OrIf} $3 == "FAT32"
    ${OrIf} $3 == "exFAT"
      StrCpy $0 "$(BadFormat)"
      Return
    ${EndIf}
    ; Some speech files sit deep enough to meet Windows' 260-character limit: no longer than the usual place, or 40.
    StrLen $1 "$LOCALAPPDATA\ClipenApp"
    ${If} $1 < 40
      StrCpy $1 40
    ${EndIf}
    StrLen $2 $Data
    ${If} $2 > $1
      StrCpy $0 "$(TooLong)"
      Return
    ${EndIf}
  ${EndIf}
  ${If} $Before != ""
  ${AndIf} $Before != $INSTDIR
  ${AndIf} ${FileExists} "$Before\${EXE}"
    StrCpy $0 "$(Elsewhere)"
    Return
  ${EndIf}
  ${If} $Place != $Usual
    ; A folder of that name with anything else in it is not ours to use, or to delete later.
    ${If} ${FileExists} "$Place\*.*"
    ${AndIfNot} ${FileExists} "$Place\${MARK}"
      FindFirst $1 $2 "$Place\*.*"
      ${DoWhile} $2 != ""
        ${If} $2 != "."
        ${AndIf} $2 != ".."
          StrCpy $0 "$(NotEmpty)"
        ${EndIf}
        FindNext $1 $2
      ${Loop}
      FindClose $1
      ${If} $0 != ""
        Return
      ${EndIf}
    ${EndIf}
    ClearErrors
    CreateDirectory "$Place"
    FileOpen $1 "$Place\${MARK}" w
    ${If} ${Errors}
      StrCpy $0 "$(ReadOnly)"
      Return
    ${EndIf}
    FileWriteUTF16LE /BOM $1 "$(MarkText)$\r$\n"
    FileClose $1
  ${EndIf}
FunctionEnd

Section "Clipen"
  !insertmacro WaitUntilClosed
  ; Only this app's own folder, made by an earlier install of it.
  ${If} ${FileExists} "$INSTDIR\${EXE}"
    RMDir /r "$INSTDIR"
  ${EndIf}
  SetOutPath "$INSTDIR"
  File /r "${SOURCE}\*.*"
  ${If} $Place != $Usual
    CreateDirectory "$Data"
    FileOpen $0 "$INSTDIR\data-beside" w
    FileClose $0
  ${EndIf}
  WriteUninstaller "$INSTDIR\Uninstall.exe"
  CreateShortCut "$SMPROGRAMS\Clipen.lnk" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${APPKEY}" "DisplayName" "Clipen"
  WriteRegStr HKCU "${APPKEY}" "DisplayVersion" "${VERSION}"
  WriteRegStr HKCU "${APPKEY}" "Publisher" "Clipen"
  WriteRegStr HKCU "${APPKEY}" "DisplayIcon" "$INSTDIR\${EXE}"
  WriteRegStr HKCU "${APPKEY}" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "${APPKEY}" "UninstallString" '"$INSTDIR\Uninstall.exe"'
  WriteRegStr HKCU "${APPKEY}" "QuietUninstallString" '"$INSTDIR\Uninstall.exe" /S'
  WriteRegDWORD HKCU "${APPKEY}" "NoModify" 1
  WriteRegDWORD HKCU "${APPKEY}" "NoRepair" 1
  ${GetSize} "$INSTDIR" "/S=0K" $0 $1 $2
  IntFmt $0 "0x%08X" $0
  WriteRegDWORD HKCU "${APPKEY}" "EstimatedSize" "$0"
  ${If} $Updating == yes
    Exec '"$INSTDIR\${EXE}"'
  ${EndIf}
SectionEnd

Section "Uninstall"
  !insertmacro WaitUntilClosed
  StrCpy $Place ""
  StrCpy $Data "$LOCALAPPDATA\ClipenApp"
  ${If} ${FileExists} "$INSTDIR\data-beside"
    ${GetParent} $INSTDIR $Place
    StrCpy $Data "$Place\Data"
  ${EndIf}
  StrCpy $1 yes
  MessageBox MB_YESNO|MB_ICONQUESTION "$(AlsoData)" /SD IDYES IDYES +2
  StrCpy $1 no
  ${If} $1 == yes
    ${If} $Place == ""
    ${OrIf} ${FileExists} "$Place\${MARK}"
      RMDir /r "$Data"
    ${EndIf}
  ${EndIf}
  Delete "$SMPROGRAMS\Clipen.lnk"
  ${If} ${FileExists} "$INSTDIR\${EXE}"
    SetOutPath "$TEMP"
    RMDir /r "$INSTDIR"
  ${EndIf}
  ${If} $Place != ""
  ${AndIfNot} ${FileExists} "$Data\*.*"
    ; Gone only when nothing else, such as projects, was put in it.
    Rename "$Place\${MARK}" "$TEMP\${MARK}"
    RMDir "$Place"
    ${If} ${FileExists} "$Place\*.*"
      Rename "$TEMP\${MARK}" "$Place\${MARK}" ; Still ours, should Clipen be put here again.
    ${EndIf}
    Delete "$TEMP\${MARK}"
  ${EndIf}
  DeleteRegKey HKCU "${APPKEY}"
SectionEnd

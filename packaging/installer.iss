; Inno Setup 6. scripts/build_release.py passes the values:
;   /DVersion=0.1.0 /DApp=<folder of the program> /DOut=<folder> [/DTex=<folder with TeX Live>]
#ifndef Version
  #error Run scripts/build_release.py
#endif
#ifdef Tex
  #define Suffix "-offline"
#else
  #define Suffix ""
#endif

[Setup]
AppId={{7CED6ED2-D4D5-4C74-B070-AC9C52E21C8F}
AppName=LaTeX Journal Editor
AppVersion={#Version}
AppVerName=LaTeX Journal Editor {#Version}
AppPublisher=Imad Safi
VersionInfoVersion={#Version}
DefaultDirName={autopf}\LaTeX Journal Editor
DefaultGroupName=LaTeX Journal Editor
DisableProgramGroupPage=yes
; For one person, without administrator rights. LaTeX packages can then be added later without a prompt.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#Out}
OutputBaseFilename=LaTeXJournalEditor-{#Version}{#Suffix}-setup
SetupIconFile=..\src\latexjournaleditor\resources\icon.ico
UninstallDisplayIcon={app}\LaTeXJournalEditor.exe
UninstallDisplayName=LaTeX Journal Editor
LicenseFile=..\LICENSE
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
WizardStyle=modern
ChangesAssociations=yes
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked
Name: tex; Description: "Open .tex files with LaTeX Journal Editor (if no other program does so already)"; GroupDescription: "File types:"
Name: bib; Description: "Offer LaTeX Journal Editor for .bib, .cls and .sty files"; GroupDescription: "File types:"
#ifndef Tex
Name: latex; Description: "Download and set up LaTeX at the first start (about 300 MB)"; GroupDescription: "LaTeX:"
#endif

[InstallDelete]
; Files of an older version. The LaTeX folder and the user's data stay.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#App}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
#ifdef Tex
Source: "{#Tex}\*"; DestDir: "{app}\texlive"; Flags: recursesubdirs createallsubdirs ignoreversion
#endif

[Icons]
Name: "{autoprograms}\LaTeX Journal Editor"; Filename: "{app}\LaTeXJournalEditor.exe"
Name: "{autodesktop}\LaTeX Journal Editor"; Filename: "{app}\LaTeXJournalEditor.exe"; Tasks: desktopicon

[Registry]
; The program and the kinds of files it opens
Root: HKA; Subkey: "Software\Classes\Applications\LaTeXJournalEditor.exe"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "LaTeX Journal Editor"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\Applications\LaTeXJournalEditor.exe\shell\open\command"; ValueType: string; ValueData: """{app}\LaTeXJournalEditor.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\LaTeXJournalEditor.Tex"; ValueType: string; ValueData: "LaTeX document"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\LaTeXJournalEditor.Tex\DefaultIcon"; ValueType: string; ValueData: "{app}\_internal\latexjournaleditor\resources\document.ico"
Root: HKA; Subkey: "Software\Classes\LaTeXJournalEditor.Tex\shell\open\command"; ValueType: string; ValueData: """{app}\LaTeXJournalEditor.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\LaTeXJournalEditor.Project"; ValueType: string; ValueData: "LaTeX Journal Editor project"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\LaTeXJournalEditor.Project\DefaultIcon"; ValueType: string; ValueData: "{app}\_internal\latexjournaleditor\resources\icon.ico"
Root: HKA; Subkey: "Software\Classes\LaTeXJournalEditor.Project\shell\open\command"; ValueType: string; ValueData: """{app}\LaTeXJournalEditor.exe"" ""%1"""
Root: HKA; Subkey: "Software\Classes\.galley"; ValueType: string; ValueData: "LaTeXJournalEditor.Project"; Flags: uninsdeletevalue uninsdeletekeyifempty
; .tex: becomes the default only when no other program has taken it. It is always offered under "Open with".
Root: HKA; Subkey: "Software\Classes\.tex"; ValueType: string; ValueData: "LaTeXJournalEditor.Tex"; Flags: createvalueifdoesntexist; Tasks: tex
Root: HKA; Subkey: "Software\Classes\.tex\OpenWithProgids"; ValueType: string; ValueName: "LaTeXJournalEditor.Tex"; ValueData: ""; Flags: uninsdeletevalue; Tasks: tex
Root: HKA; Subkey: "Software\Classes\.bib\OpenWithProgids"; ValueType: string; ValueName: "LaTeXJournalEditor.Tex"; ValueData: ""; Flags: uninsdeletevalue; Tasks: bib
Root: HKA; Subkey: "Software\Classes\.cls\OpenWithProgids"; ValueType: string; ValueName: "LaTeXJournalEditor.Tex"; ValueData: ""; Flags: uninsdeletevalue; Tasks: bib
Root: HKA; Subkey: "Software\Classes\.sty\OpenWithProgids"; ValueType: string; ValueName: "LaTeXJournalEditor.Tex"; ValueData: ""; Flags: uninsdeletevalue; Tasks: bib

[Run]
#ifdef Tex
Filename: "{app}\LaTeXJournalEditor.exe"; Description: "Start LaTeX Journal Editor"; Flags: nowait postinstall skipifsilent
#else
Filename: "{app}\LaTeXJournalEditor.exe"; Parameters: "--setup-tex"; Description: "Start LaTeX Journal Editor and set up LaTeX"; Flags: nowait postinstall skipifsilent; Tasks: latex
Filename: "{app}\LaTeXJournalEditor.exe"; Description: "Start LaTeX Journal Editor"; Flags: nowait postinstall skipifsilent; Tasks: not latex
#endif

[UninstallDelete]
; What the program itself wrote into its folder: caches and added LaTeX packages
Type: filesandordirs; Name: "{app}\texlive"
Type: dirifempty; Name: "{app}"

[Code]
procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  S, D: String;
begin
  if Step = usPostUninstall then
  begin
    { .tex goes back only if it still points to this program }
    if RegQueryStringValue(HKA, 'Software\Classes\.tex', '', S) and (S = 'LaTeXJournalEditor.Tex') then
      RegDeleteValue(HKA, 'Software\Classes\.tex', '');
    D := ExpandConstant('{localappdata}\LaTeXJournalEditor');
    if DirExists(D) and not UninstallSilent then
      if MsgBox('Also delete the settings, downloaded templates, recovery copies and the LaTeX installation of LaTeX Journal Editor?' + #13#10 + D + #13#10#13#10 + 'Your own projects are not touched, except sample projects in this folder.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(D, True, True, True);
  end;
end;

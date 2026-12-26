# Installs a setup file into a test folder, checks the result, removes it and checks that nothing is left.
# Usage: powershell -File scripts\test_installer.ps1 <setup.exe> [-Offline]
param([Parameter(Mandatory)][string]$Setup, [switch]$Offline)
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:TEMP 'LJE Test Folder\LaTeX Journal Editor'
$classes = 'HKCU:\Software\Classes'
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'LaTeX Journal Editor.lnk'
$bad = 0
function Check($what, $ok) { if ($ok) { "ok    $what" } else { "FAIL  $what"; $script:bad++ } }
function State {
    foreach ($e in '.tex', '.bib', '.cls', '.sty', '.galley') {
        $p = "$classes\$e"
        if (Test-Path $p) {
            $ids = if (Test-Path "$p\OpenWithProgids") { ((Get-Item "$p\OpenWithProgids").GetValueNames() | Sort-Object) -join ',' } else { '' }
            "$e|$((Get-Item $p).GetValue(''))|$ids"
        } else { "$e|none" }
    }
}
if (Test-Path $link) { throw 'LaTeX Journal Editor is already installed here. The test would remove it.' }
$before = (State) -join "`n"
$p = Start-Process $Setup -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/DIR=`"$dir`"", '/TASKS="tex,bib"', "/LOG=`"$env:TEMP\lje-setup.log`"" -Wait -PassThru
Check "setup exit code $($p.ExitCode)" ($p.ExitCode -eq 0)
Check 'program is there' (Test-Path "$dir\LaTeXJournalEditor.exe")
Check 'Start Menu entry' (Test-Path $link)
Check '.galley opens with the program' ((Get-Item "$classes\.galley").GetValue('') -eq 'LaTeXJournalEditor.Project')
Check '.tex offers the program' ((Get-Item "$classes\.tex\OpenWithProgids").GetValueNames() -contains 'LaTeXJournalEditor.Tex')
$old = $before -split "`n" | Where-Object { $_ -like '.tex|*' }
if ($old -ne '.tex|none') { Check '.tex keeps its former program' ((Get-Item "$classes\.tex").GetValue('') -eq ($old -split '\|')[1]) }
# Run it as on a computer without Python and TeX
$save = @{}; foreach ($n in 'PATH', 'LJE_HOME', 'LJE_TEXLIVE', 'LJE_SMOKE', 'LJE_NO_SYSTEM_TEX') { $save[$n] = [Environment]::GetEnvironmentVariable($n) }
$home2 = Join-Path $env:TEMP 'LJE Test Folder\Ann Example'
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"; $env:LJE_HOME = $home2; $env:LJE_TEXLIVE = $null; $env:LJE_NO_SYSTEM_TEX = '1'
$env:LJE_SMOKE = '1'
$g = Start-Process "$dir\LaTeXJournalEditor.exe" -Wait -PassThru
Check "window starts and closes, exit code $($g.ExitCode)" ($g.ExitCode -eq 0 -and -not (Test-Path "$home2\errors.log"))
$env:LJE_SMOKE = $null
if ($Offline) {
    foreach ($s in 'ieee-journal', 'elsevier-article') {
        Copy-Item -Recurse "$dir\_internal\latexjournaleditor\resources\samples\$s" "$home2\$s"
        $o = & "$dir\latex-journal-editor.exe" build "$home2\$s"
        Check "builds the sample ${s}: $($o | Select-Object -First 1)" ($LASTEXITCODE -eq 0)
    }
    $o = & "$dir\latex-journal-editor.exe" convert "$home2\ieee-journal" elsarticle-num -o "$home2\converted"
    Check "converts IEEE to Elsevier: $($o | Select-String '^build')" ($LASTEXITCODE -eq 0)
}
foreach ($n in $save.Keys) { [Environment]::SetEnvironmentVariable($n, $save[$n]) }
$u = Start-Process "$dir\unins000.exe" -ArgumentList '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART' -Wait -PassThru
for ($i = 0; $i -lt 60 -and (Test-Path $dir); $i++) { Start-Sleep -Milliseconds 500 }
Check 'uninstalled, folder is gone' (-not (Test-Path $dir))
Check 'Start Menu entry is gone' (-not (Test-Path $link))
$after = (State) -join "`n"
Check 'file types are as before' ($after -eq $before)
if ($after -ne $before) { $before; '--'; $after }
Check 'no registry keys left' (-not (Test-Path "$classes\LaTeXJournalEditor.Tex") -and -not (Test-Path "$classes\LaTeXJournalEditor.Project") -and -not (Test-Path "$classes\Applications\LaTeXJournalEditor.exe"))
Remove-Item -Recurse -Force (Join-Path $env:TEMP 'LJE Test Folder') -ErrorAction SilentlyContinue
if ($bad) { "$bad checks failed"; exit 1 } else { 'All checks passed' }

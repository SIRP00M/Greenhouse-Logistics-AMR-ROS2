# Windows helper: run the testbench inside WSL. Usage: .\run_tests.ps1 [pytest args]
# Works for a checkout on a Windows drive or inside WSL (\\wsl$\<distro>\...). Distro: $env:AMR_WSL_DISTRO (default Ubuntu-24.04).
$distro = if ($env:AMR_WSL_DISTRO) { $env:AMR_WSL_DISTRO } else { "Ubuntu-24.04" }
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if ($here -match '^\\\\wsl(\$|\.localhost)\\[^\\]+(\\.*)$') { $linux = $Matches[2] -replace '\\', '/' }
else { $linux = (wsl -d $distro -- wslpath -a ($here -replace '\\', '/')).Trim() }
wsl -d $distro -- bash "$linux/run_tests.sh" @args
exit $LASTEXITCODE

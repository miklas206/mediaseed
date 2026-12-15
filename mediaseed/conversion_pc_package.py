"""Build the download from the same source as the installed app. No user data."""

import io
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

PYTHON_URL = "https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip"
FFMPEG_URL = (
    "https://www.gyan.dev/ffmpeg/builds/packages/ffmpeg-9.1-essentials_build.zip"
)
PYTHON_SHA = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"
FFMPEG_SHA = "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd"
PYTHON_EXE = "fc50e7da042c5afdf66de615ddeb8aeea12bbfe098edd81b82340dbd9d8d0da6"
PYTHON_DLL = "b197419fe856549a3615d2040de386aca089b8c4a76905079dd2fed2bad528b4"
FFMPEG_EXE = "ed8f66cb877087a96f5bbb40a2944f0e764f2ad8870d5cb647360d912e62bc07"
RUNTIME = "tools-3.14.11-9.1"


def bootstrap():
    return " ".join(
        line.strip()
        for line in f"""
    $ErrorActionPreference='Stop';
    $ProgressPreference='SilentlyContinue';
    [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12;
    if(-not [Environment]::Is64BitOperatingSystem){{throw 'Windows 64 bit required'}};
    $homeDir=Join-Path $env:LOCALAPPDATA 'MediaSeed/PC';
    $bin=Join-Path $homeDir '{RUNTIME}';
    function Confirm-MediaSeedHash($File,$Expected){{
        if((Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash -ne $Expected){{throw 'File verification failed. Do not start the worker.'}}
    }};
    function Test-MediaSeedRuntime($Folder){{
        Confirm-MediaSeedHash (Join-Path $Folder 'python.exe') '{PYTHON_EXE}';
        Confirm-MediaSeedHash (Join-Path $Folder 'python314.dll') '{PYTHON_DLL}';
        Confirm-MediaSeedHash (Join-Path $Folder 'ffmpeg.exe') '{FFMPEG_EXE}'
    }};
    if(-not (Test-Path -LiteralPath $bin)){{
        $scratch=Join-Path $homeDir ([Guid]::NewGuid().ToString('N'));
        New-Item -Path $scratch -ItemType Directory -Force | Out-Null;
        try{{
            $python=Join-Path $scratch 'python.zip'; $ffmpeg=Join-Path $scratch 'ffmpeg.zip';
            $runtime=Join-Path $scratch 'tools'; $tools=Join-Path $scratch 'video';
            Write-Host 'Henter Python og FFmpeg. Dette sker kun ved installation og nye versioner.';
            Invoke-WebRequest -UseBasicParsing -Uri '{PYTHON_URL}' -OutFile $python;
            Confirm-MediaSeedHash $python '{PYTHON_SHA}';
            Invoke-WebRequest -UseBasicParsing -Uri '{FFMPEG_URL}' -OutFile $ffmpeg;
            Confirm-MediaSeedHash $ffmpeg '{FFMPEG_SHA}';
            Expand-Archive -LiteralPath $python -DestinationPath $runtime;
            Expand-Archive -LiteralPath $ffmpeg -DestinationPath $tools;
            $ff=(Get-ChildItem -LiteralPath $tools -Recurse -Filter ffmpeg.exe -File);
            if(@($ff).Count -ne 1){{throw 'FFmpeg missing'}};
            Copy-Item -LiteralPath $ff.FullName -Destination $runtime;
            Test-MediaSeedRuntime $runtime;
            [IO.Directory]::Move($runtime,$bin)
        }} finally{{Remove-Item -Recurse -Force -LiteralPath $scratch}}
    }};
    Test-MediaSeedRuntime $bin;
    """.splitlines()
    ).strip()


def launcher():
    return f"""@echo off
setlocal
cd /d "%~dp0"
if not exist "%~dp0worker.py" goto missing
"%SystemRoot%\\System32\\WindowsPowerShell\\v1.0\\powershell.exe" -NoLogo -NoProfile -NonInteractive -Command "{bootstrap()}"
if errorlevel 1 goto failed
set "PY=%LOCALAPPDATA%\\MediaSeed\\PC\\{RUNTIME}\\python.exe"
echo.
echo 1. Start naar pc'en er ledig i fem minutter
echo 2. Modtag job nu
echo 3. Par med MediaSeed igen
echo 4. Glem parring paa denne pc
choice /C 1234 /N /M "Vaelg 1-4 "
if errorlevel 5 goto failed
if errorlevel 4 goto forget
if errorlevel 3 goto pair
if errorlevel 2 goto now
"%PY%" -I -B "%~dp0worker.py"
goto done
:now
"%PY%" -I -B "%~dp0worker.py" --now
goto done
:pair
"%PY%" -I -B "%~dp0worker.py" --pair
goto done
:forget
"%PY%" -I -B "%~dp0worker.py" --forget
goto done
:missing
echo Pak hele ZIP-filen ud foerst.
goto failed
:failed
echo Installationen blev afbrudt. Tjek Windows 10 eller nyere, netvaerket og filkontrollen.
pause
exit /b 1
:done
pause
"""


GUIDE = """MediaSeed til Windows 10 og 11, x64

1. Pak hele arkivet ud på pc'en. Dobbeltklik på Start MediaSeed.cmd.
2. Ved første start hentes Python og FFmpeg automatisk. Deres kontrolsummer
   kontrolleres før installation. Ingen ændring af systemets PATH eller administratoradgang.
3. Vælg 1 for at starte nye job efter fem minutter uden tastatur- eller museaktivitet
   i din Windows-session. Vælg 2 for at arbejde straks. Et igangværende job fortsætter.
4. Skriv den HTTPS-adresse, du åbner MediaSeed på. Windows skal stole på certifikatet.
   Opret en engangskode i Konvertering → Bibliotek → Windows-pc'er og indtast den.
5. Vælg pc'en ved de ønskede biblioteksfiler. Der sendes én komplet kildefil pr. job
   til pc'en. Sørg for plads til to kopier plus 512 MiB. Serveren kontrollerer svaret.
   HDR og Dolby Vision kræver serveren. Originalen forbliver på serveren.

Lad programmet være åbent, mens pc'en arbejder. Hvis nettet forsvinder,
genoptages filoverførslen på samme pc. Hvis selve programmet afsluttes midt i
kodningen, starter den ufærdige kodning forfra på samme pc næste gang.
Ved afbrudt forbindelse under et job skal du beholde parringen.
MediaSeed kan vælge serveren efter 45 sekunder for job, der endnu ikke er reserveret.
For at frigive et allerede reserveret job skal du annullere det i køen.
Fjern pc'en fra MediaSeed for at tilbagekalde adgangen. Brug 4 efter afsluttede
job for også at fjerne den lokalt beskyttede nøgle. Midlertidige mediefiler kan
ligge under %LOCALAPPDATA%\\MediaSeed\\PC ved afbrudt overførsel.

Opdatér ved at lukke programmet, hente det nye arkiv og pakke det ud.
Den gemte parring og allerede hentede blokke genbruges på samme Windows-konto.
Hent kun programmet fra din egen MediaSeed-server.

Python 3.14.11 og FFmpeg 9.1 hentes fra deres respektive distributører.
https://www.python.org/downloads/release/python-31411/
https://www.gyan.dev/ffmpeg/builds/
"""


def windows_zip():
    out = io.BytesIO()
    with ZipFile(out, "w") as archive:
        for name, value in [
            ("Start MediaSeed.cmd", launcher()),
            (
                "worker.py",
                Path(__file__)
                .with_name("windows_worker.py")
                .read_text(encoding="utf-8"),
            ),
            ("Laes mig.txt", GUIDE),
        ]:
            entry = ZipInfo(name, (2026, 12, 15, 0, 0, 0))
            archive.writestr(
                entry,
                value.replace("\r\n", "\n").replace("\n", "\r\n").encode("utf-8"),
                compress_type=ZIP_DEFLATED,
            )
    return out.getvalue()

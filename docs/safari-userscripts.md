# MediaSeed på iPhone gennem Userscripts

Installer den gratis Userscripts-app fra https://apps.apple.com/dk/app/userscripts/id1463298887 og følg vejledningen under Browserudvidelse i MediaSeed. Der kræves hverken Mac, Developer-medlemskab eller egen app-signering. Den selvstændige Safari ZIP-pakke er fortsat kun udviklerkilde.

Scriptet understøtter NordicBytes og Sagmire samt den MediaSeed-adresse, det installeres fra. Det viser en knap på siden, ikke et menupunkt i Safaris native menu. Vælg et konkret link; på MediaSeed vælges det ventende link, hvorefter de normale formularer og adgangskontroller gælder. Ingen download startes automatisk. Torrentmetadata hentes med trackerens eksisterende login; RSS hentes ikke. Øvrige trackers kræver en særskilt tilpasning.

Op til fem ventende links gemmes lokalt i Userscripts. De udløber efter 15 minutter og ryddes ved næste scriptbrug; lukning af Safari rydder dem ikke. De slettes efter vellykket åbning i MediaSeed eller brugerens Ryd-handling. Private URL'er og torrentbytes transporteres ikke i navigationsadressen. Scriptet indeholder kun serveradressen, ikke credentials. Installér fra samme adresse som normalt bruges til MediaSeed; ved adresseskift fjernes det gamle script.

Den offentlige installationsrute /browser/mediaseed.user.js validerer den ønskede adresse mod requestens host og port. Appens eksisterende hostvalidering og alle beskyttede API-ruter bevares. Scriptets kilde samles fra de eksisterende pakkede fælles browserfunktioner og static/safari-userscript.js. Docker og wheel medtager automatisk disse filer; ingen databaseændring eller manuel serverkonfiguration kræves ved installation/opdatering.

Reference: qlerup/fjordseed main 687312aa7230f6aa4577f8b7b0855738a23746de, safari_setup.py, safari-userscript/runtime.js, panel.js og README. MediaSeed bruger sit eget eksisterende import-event og egne formularer frem for FjordSeeds endpoints. Userscripts dokumentation: https://github.com/quoid/userscripts.

Test: pytest tests/test_safari_setup.py tests/test_extension_packages.py; node tests/verify_safari_userscript.cjs med MEDIASEED_TEST_SCRIPT pegende på genereret script. Browsertesten bruger udelukkende kunstige data, GM-lager og netværkssvar. Fysisk iPhone-installation, Userscripts-tilladelser, tracker-login og HTTPS-tillid er endnu ikke fysisk verificeret. Den første iPhone-test skal sende ét lovligt testlink, kontrollere den rigtige formular og afbryde uden at starte en download.

# MediaSeed

## 0.1.83 · Fremdrift ud for hver film

I **Konvertering → Kø** står serverens aktuelle trin, procent, hastighed og eventuelle resttid direkte ud for den aktive film. Tidligere film markeres som verificeret, når serveren går videre. Efterfølgende film står som afventende. **Samlet** måler hele opgaven. En film kan have flere trin med hver sin procent. Videohastigheden beregnes ud fra de seneste 30 sekunders målinger efter mindst 12 sekunders fremdrift. Visningen følger det eksisterende loft på 30 titler i filmoversigten. For en senere film vises dens aktive trin under hovedtitlen.

## 0.1.82 · Tid og fremdrift pr. trin

Under **Konvertering → Kø** viser den øverste bjælke den samlede fremdrift og antallet af godkendte film. Den nederste viser det aktuelle trin. Når serveren kan måle en stabil læsning, vises hastighed og anslået resttid for trinnet efter mindst 12 sekunder. Pauser, spring og manglende målinger nulstiller estimatet. Den samlede procent er vægtet efter arbejdstrin og er ikke en tidsprognose.

Åbn **Detaljer og placering** for at se, hvilke film der er godkendt, i gang eller venter. En ny video starter med sine egne målinger. En tidligere fejltekst ryddes, når jobbet arbejder igen.

## 0.1.81 · Filnavn og fremdrift i køen

I **Konvertering → Kø** viser MediaSeed det valgte tag, den aktuelle video i pakken og den samlede fremdrift. **Detaljer og placering** viser den aktuelle videos planlagte filnavn, kildens navn og mappen til kopien hver for sig. Navngivningen og filerne er uændrede.

Under videokodningen viser køen hastighed og anslået resttid for den aktuelle video. Derefter kan du følge oprettelsen af AC-3, samlingen af lyd og video og kontrollen af originalsporene. Samlet fremdrift vægter trinnene pr. video og er ikke et tidsestimat. Når Linux viser læsepositionen, gælder procenten i det aktuelle trin den viste fil. Hvis målingen mangler, vises trinnet uden procent. Når sporoplysningerne opdateres, tillades op til 30 minutter uden ny læsefremdrift og højst seks timer i alt. En pause i målingerne og en utilgængelig konverteringsmaskine har hver sin besked.

På mobilen har **Downloads** søgning, filtre, sortering og en pil til at vende rækkefølgen direkte over listen. Søg med ord i valgfri rækkefølge. Eksempelvis finder `2010 sintel` også `Sintel.2010`. Udvid en torrent for at læse hele navnet. I **Ekstra kilder** får hjælpetekster plads til at bryde over flere linjer.

Når du skifter mellem faner i den åbne app, husker den din placering. Under **Søg** følger den resultatet og en åben filliste, så længe de stadig findes. Ved genindlæsning eller udlogning kan en ny søgning være nødvendig.

**Vis hele navnet** kan hente et afkortet navn fra en understøttet offentlig kildes metadata, hvis kilden leverer det. Målingen via MediaVPN giver langsomme opslag mindre grupper og prøver udskudte opslag enkeltvis. Et manglende svar fra peers kan stadig betyde ukendt tilgængelighed. Antallet af seedere i søgeresultatet er kildens oplysning.

## 0.1.80 · Original NFO og egen upload

Ved nye konverteringer gemmer MediaSeed som standard en tilhørende NFO separat i databasen. Administratorer kan hente den under **Konvertering → Historik → Detaljer og placering**, også efter fjernelse af originalen. Arkivet har plads til op til 20 NFO-filer pr. job på højst 1 MiB hver. Ældre konverteringer får ingen automatisk efterregistrering.

Under **Gennemgå valg** kan du uafhængigt vælge at arkivere originalens NFO, kopiere den til filmmappen eller kopiere billeder. De to kopivalg er som standard slået fra. Indbyggede vedhæftninger som skrifttyper, kapitler og eksterne undertekster er fortsat slået til ved en ny installation. Eksisterende valg for disse bevares.

**Klargør upload** foreslår nu nyt navn og egen MDTECH-NFO til en enkelt konverteret film. Du gennemgår valgene før klargøring. Ved bekræftet kildekreditering kan uploaderen bruge den arkiverede NFO som separat bilag. Kun den nye NFO følger med filmen i torrenten som standard. Pakker med flere film og mux-job beholder deres hidtidige valg. Genvejen offentliggør ingenting.

## 0.1.79 · Omdøbning og kontrol af uploadede film

Ved klargøring i samme mappe følger filnavnet med i både konverteringshistorikken og kvitteringens filliste. Den eksisterende journal kan rulle begge ændringer tilbage ved fejl.

**Fjern original** genkender også det tidligere genererede navn, hvis det kan knyttes til den registrerede omdøbning og den verificerede kopi. Hvis kun filmens ændringstid afviger ud over et eventuelt fælles skift af enhedsnummer, kan MediaSeed kontrollere hele den tidligere upload mod den lokalt gemte torrent. Det kræver én film, en dokumenteret kobling til konverteringen og samme filstørrelse og filnummer. Kontrollen læser filerne lokalt og kan tage flere minutter. Den fortsætter, når dialogen lukkes. Åbn den igen for at se resultatet.

Ved fejl eller manglende bevis forbliver sletning fra Historik blokeret. Resultatet gemmes under MediaSeeds datamappe og kan kun genbruges for samme upload, kvittering og uændrede filer. Den normale godkendelse af en uændret kopi kræver fortsat ingen upload. Seedkrav og særskilt bekræftelse gælder stadig.

## 0.1.78 · Fjern original efter opfyldt seedkrav

Under **Konvertering → Historik → Mere → Fjern original** viser MediaSeed, hvordan originalen opfylder kravet. Der kræves mindst 50 timers seeding eller den valgte krediterede ratio på mindst 1. En aktiv oprydningsregel skal også være opfyldt. MediaSeed bruger egne målinger. Kontrollér eventuelle særkrav på trackeren.

Kopien skal være verificeret og ligge uden for den mappe, der slettes. Du kan uploade og seede den senere. En ændring af mediepuljens enhedsnummer accepteres kun, når både original og kopi viser samme skift på mergerfs, og stier, størrelse, ændringstid og filnumre stadig stemmer. Den endelige kontrol kræver uændrede filer siden gennemgangen. En pakke med andre videoer bevares. Fjernelse fra Historik kræver fortsat din bekræftelse. Tidlig bekræftelse i Downloads kan ikke omgå seedkravet for en færdig konverterings original.

## 0.1.77 · Original lyd og videokvalitet

Konvertering beholder alle originale lydspor, også TrueHD Atmos og Dolby Digital Plus Atmos. På både serveren og ved samling af en pc-konvertering kontrollerer MediaSeed hvert originalspors komprimerede lyd med SHA-256, før kopien kan godkendes. Det tager ekstra læsetid. Tidligere valg om at frasortere lyd gælder ikke længere. Opdatér både appen og konverteringstjenesten.

Nye konverteringer genbruger et passende AC-3-spor på hovedsproget eller laver ét til ældre afspillere. Film med 5.1 eller 7.1 får ved behov AC-3 5.1 på 640 kbit/s. Stereo får 256 kbit/s og mono 192 kbit/s. Understøttede formater med tre til fem kanaler får 448 kbit/s. Reserven bruger 48 kHz, er komprimeret med tab og indeholder ingen nye Atmos-data. Ved manglende programlyd dannes ingen reserve. Beskrivende lyd, kommentarspor og andre sprog tæller ikke som reserve. Mangler sprogmærker, kan sprog ikke skelnes sikkert.

På hovedsproget prioriteres TrueHD Atmos. Hvis det mangler, prioriteres original E-AC-3 Atmos. Ellers foretrækkes tabsfri surroundlyd, når den findes. Almindelig E-AC-3 placeres efter AC-3 af hensyn til ældre afspillere. Første spor er standard. Tidligere køjob færdiggøres med deres gemte indstillinger.

I **Gennemgå valg** viser hver målt film kildens videobitrate, målet og forventet filstørrelse. Vælg 20, 30 eller 40 Mbit/s til H.265. Serverens loft er henholdsvis 30, 45 og 60 Mbit/s. Lavere mål kan koste detaljer. P7 prioriterer detaljer, P5 afvejer fart og kvalitet, og P4 prioriterer hastighed. Ingen profil garanterer tabsfrit billede. Historik viser de faktiske målinger for op til 30 videoer pr. job. Manglende målinger vises med en streg.

## 0.1.76 · Find plakaten trods et forkert år i filnavnet

MediaSeed prøver først filmens titel og år. Giver det ingen resultater, prøver serveren samme rensede titel uden årsfilter. Den bruger kun en plakat ved ét entydigt titelmatch og højst ét års forskel. Film med samme navn, manglende år i filnavnet, serier og usikre svar udløser ingen gæt. Filnavne, visningsår fra filerne og rækkefølgen i konvertering bevares.

Opdateringen gør tidligere resultatløse opslag klar til en ny prøve én gang. Allerede fundne plakater, trackerbilleder og den gemte TMDB-adgang bevares. Billedlageret klargøres automatisk ved ny installation og opdatering.

## 0.1.75 · En plakat og en titel pr. film

**Konvertering → Find film** viser titler, udgivelsesår og spilletid fra de enkelte videoer. Film i samme pakke står samlet med den ældste først. Søg på film eller pakkenavn, eller vælg år, titel eller besparelse. Gennemgangen viser rækkefølgen, før du lægger filmene i kø. Når en film er færdig, kan de resterende film stadig foreslås. En delvis konvertering spærrer for at slette hele originalpakken via jobbet.

MediaSeed bruger den eksisterende forbindelse under **Upload → TMDB-tilknytning** til at finde manglende plakater i Downloads og Konvertering. På en frisk installation er denne del valgfri. Kun en renset titel, eventuelt årstal og om der søges på en film eller serie sendes til TMDB. Plakater og negative svar gemmes lokalt i et afgrænset lager. Manglende forbindelse, tvetydige resultater eller manglende billeder blokerer hverken valg eller konvertering. Originale navne, filindeks og målfiler bevares.

## 0.1.74 · Luft i menuknappen

På de smalleste telefoner har navnet på den valgte side mere plads til kanten, også mens menuen er åben. Topbjælken har samme højde som før.

## 0.1.73 · Én fast menu på telefonen

Tryk på menuen ved logoet for at skifte side. I Konvertering står den valgte fane i toppen. Du kan vælge Find film, Bibliotek, Kø og Historik direkte i menuen, også langt nede i listen. Fanerne på selve siden ruller væk med indholdet. Telefonen bruger den samme bjælke på højkant og på langs. Dit valg af menu på computeren er bevaret.

Når du åbner Vis filer i Søg, bliver din placering i fillisten bevaret, selv når andre kilder svarer eller målinger ændrer højden på et resultat. Det gælder både offentlige resultater og trackere, så længe resultatet er på den viste side. En ny søgning starter med lukkede fillister.

På Downloads bliver du også ved den sidste torrent, når listen opdaterer hastigheder eller ledig lagerplads. Knappen Vis filer beholder fokus.

## 0.1.72 · Behold din plads i torrentlisten

En åben torrent og dens filliste bliver på plads, når MediaSeed opdaterer hastigheder og status. Det gælder også, hvis rækkefølgen ændres på samme side under sortering efter hastighed. På telefonen står oplysningerne i to kolonner, når der er plads.

Når du vender telefonen, kan menuen dele én række med logoet. En torrents handlinger åbner ved siden af knappen, hvis der er for lidt plads over og under den. I “Tilføj torrent” kan du rulle mellem felterne, mens knapperne nederst har plads til en synlig fokusramme.

## 0.1.71 · Stabile knapper

Menuknapperne bliver på plads, når du rører ved kanten. Knapperne i en torrents handlingsmenu er mindst 44 px høje. “Find flere kilder” er også med, når listen indlæses hurtigere end menuen. Når den ældste måling udløber, bliver markøren i den ende af grafen, du undersøger.

## 0.1.70 · Mere plads på mobilen

Logoet står først i topbjælken. Menuen bruger pladsen ved siden af logoet på brede skærme. Søgning, konvertering og upload har enklere underfaner, og tallene for overførsler står ved siden af hinanden, når der er plads.

## 0.1.69 · Afstand ved valg af film

På mobil står placering og tag under hinanden ved fælles gennemgang. Der er
plads til fokusmarkeringen mellem filmens indstillinger og handlingsbjælken.

## 0.1.68 · Konvertering på mobil og pc

Vælg **Find film** for fuldførte downloads eller **Bibliotek** for lokale
filer. Åbn indstillinger på én film, eller markér flere og gennemgå valget
før køstart. Størrelser og besparelser er estimater. Følg aktive og ventende
job i **Kø**. I **Historik** kan du søge, filtrere og klargøre upload.
Filhandlinger ligger under **Mere** og kræver en særskilt bekræftelse.

Fanerne understøtter piletaster, Home og End. På høje skærme følger de med
ned gennem listen. Overgange følger dine indstillinger for reduceret bevægelse.
Opdateringen kræver ingen nye tjenester og ændrer ingen eksisterende job.

Ved installation og opdatering på en mergerfs-vært klargør den eksisterende
`deploy/install_pool_rename.py` også tomme arbejdsmapper til konvertering og
upload, når oprettelse af filer kræver en eksisterende sti på disken. Den
bevarer diskpuljens pladsgrænse, ejere og adgangslister. Eksisterende filer og
databaser bliver liggende. `--preview --pool <monteringspunkt>` viser planen.
Hvis jobkøen ikke kan læses, blokeres opdatering med en forklaring.

## 0.1.67 · Bekræftet start af ekstra kilder

qBittorrent kan kortvarigt vise den gamle pausestatus efter start. MediaSeed
afventer nu, at den valgte ekstra kilde faktisk kommer i kø eller går i gang.
Start sendes kun én gang. En manuel pause efter start bliver respekteret.

## 0.1.66 · Sammenhængende grafer

Hastighed og trackerhistorik viser hele forløbet mellem første og sidste kendte
punkt med én fuldt optrukket linje. Gitter og aflæsningsmarkør er også
optrukne. Teksten under grafen fortæller, hvis der er pauser i målingerne.
Hold fingeren på grafen, eller brug piletaster, for at aflæse et tidspunkt.
Når værdien er uændret, viser grafen en vandret linje. Den gemte historik
og tallene i tabellen kommer fortsat fra de faktiske målinger.

## 0.1.64 · Hent resten af en afbrudt del

Med MediaVPN 0.2.53 kan en ekstra kilde hjælpe, selv når alle manglende dele
allerede er påbegyndt. qBittorrent vælger de blokke, der mangler. MediaSeed
medregner kun leverede blokke i dele, som klienten har godkendt. Tallet for
en mulig lokal kilde er en øvre grænse for den resterende mængde.

## 0.1.63 · Én søgning, ekstra kilder og interaktive grafer

### Søg og sammenlign

**Søg → Alle kilder** sender din søgning til aktiverede offentlige søgetjenester og dine
tilknyttede trackere. Vælg **Trackere** eller **Offentlige** før søgningen for at afgrænse den.
Brug **Filtre** til at vælge en enkelt kilde, sortering, antal seedere og trackerfordele.
Standardgrænsen er én seeder. Kildestatus viser, hvem der har svaret, og giver mulighed
for at prøve igen. Kun offentlige fund får en aktiv måling af tilgængelighed.

**Vis filer** åbner en filliste, når kilden har leveret metadata.
**Sammenlign** viser fund fra flere kilder med samme normaliserede titel og nøjagtig
samme antal byte. Hvert fund beholder sin egen tilføjelsesknap og sine egne vilkår.
Pris og forventet ratio er skøn for download af hele udgivelsen ved de viste satser.
Kontrollér udløbstiden for globale kampagner og trackerens regler om seeding.

### Hjælp til en download, der står stille

Åbn **Downloads → ⋯ → Find flere kilder** på en aktiv, ufærdig torrent. Her kan du
finde kilder manuelt, fravælge automatisk hjælp for denne download, følge godkendte
byte og stoppe en ekstra kilde. Administratoren finder **Ekstra kilder** under
**Visning** i downloadfiltrene eller via **Indstillinger** i dialogen.

- Automatisk hjælp er slået til for offentlige torrents. Efter 15 minutter uden
  fremgang og med nul hastighed tjekkes først andre downloads i køen. Hvis der er
  nye peers til samme torrent, får de 15 minutter til at hjælpe. Ellers leder
  MediaSeed efter andre kilder. Offentlig søgning efter hjælp bruger torrentens titel
  og forudsætter aktiveret DHT. En måling af 100 % er et øjebliksbillede.
- Hver privat tracker kræver et aktivt valg. Nye hjælpekilder fra trackere kræver
  som standard 100 % freeleech. Det kræver endnu et særskilt valg at sende private
  titler til offentlige søgetjenester. Private links og nøgler deles aldrig med dem.
- MediaSeed kræver v1-metadata, alle filer valgt og en identisk rækkefølge af
  stykker med samme længder og hashes. Navne og størrelse alene er utilstrækkelige.
  MediaVPN 0.2.53 eller nyere leverer funktionen. qBittorrent kontrollerer selv de
  modtagne stykker. Originalen forbliver i sin egen mappe og sin egen kø.
- Der bruges højst én ekstra kilde ad gangen. En ny kilde får en separat mappe,
  og der skal være plads til en hel kopi ud over køen og lagerreserven.
  Efter 30 minutter uden nye bekræftede byte til originalen afsluttes hjælpen.
  Stop sletter ingen filer. En færdig privat kilde kan fortsætte med at seede.
  Også lokal overførsel kan tælle som download og påvirke ratioen.

### Grafer

Tryk på download- eller uploadhastigheden for at se de seneste 24 målinger i fanen.
Under **Trackere** kan du vælge en måling og en periode. Træk hen over kurven,
brug mus eller piletaster, eller åbn tabellen. Du kan se både reel trafik og krediteret
trafik. En note under grafen viser, om der er pauser eller nulstillinger. En samlet ændring
vises kun over en sammenhængende måling.

## 0.1.62 · Mere plads til downloads på telefonen

På telefonen viser topmenuen og de to dokmenuer Downloads, Søg, RSS, VPN og Mere.
Åbn **Mere** for at finde Trackere, Overblik, Konvertering og Upload.
På en stor skærm kan du stadig se alle otte punkter på én gang.
Sidepanelet og den kompakte menu følger dit valg i indstillingerne.

I **Downloads** kan du søge i listen med det samme. Åbn **Filtre** for at vælge
status, tracker, kilde og sortering. **Vis filer** åbner filerne i en torrent.
Når du markerer flere torrents på en lille skærm, viser en bjælke antallet.
Tryk på **Handlinger** for at flytte eller fjerne dem og på **Skjul** for at
fortsætte med at vælge. **Luk** rydder markeringen.

Kontostatistik og kø ligger under listen. En tom kø og problemer med forbindelsen
vises fortsat over listen. Ved en offentlig søgning og en trackersøgning viser
**Filtre** også den valgte sortering og det mindste antal seedere.

I toppen forbinder to lysbaner internettet, MediaVPN, MediaSeed og lageret.
Blå viser download og grøn viser upload. Lysene bevæger sig med retningen af
den målte trafik, når VPN er verificeret. En gammel måling eller manglende
forbindelse stopper trafikanimationen. Vælg **Detaljer** for at åbne VPN.
Animationerne respekterer indstillingen for reduceret bevægelse.
Bruger du Andedammen, ligger **Pause dammen** under **Indstillinger → Udseende**.

## 0.1.61 · Afstand i uploadformularen

Mappefiltre, hjælpetekst og forhåndsvisning har plads til tastaturfokus.
Kopiér beskrivelse og Opdatér står med 12 px afstand og kan gå på hver sin linje.
Færdige uploads har luft om titlen, knapper til nøgleord og valg af bibliotek.
Lange filnavne bliver inden for formularens bredde i WebKit.

## 0.1.60 · Bedre plads til knapper og tastaturfokus

I søgning, filtre, torrentlisten og uploadguiden er der mere plads mellem
tekster, knapper og kanter. På smalle pc-vinduer og telefoner får topmenuen
sin egen række. Alle otte punkter er synlige, og fokusrammen har fri plads.

## 0.1.59 · Gennemgå og genoptag en klargøring

Upload kører i MediaSeed med MediaSeeds login og jobhistorik. Den selvstændige MediaUpload har sin egen kø.

- Gennemgå kilde, mål, eksempel på endeligt filnavn, bilag og fri plads, før du lægger et job i kø. Appen kontrollerer de valgte filer og adgangen igen ved godkendelse. Ved kopiering medregnes en sikkerhedsmargen på mindst 1 GiB.
- I en sikker browserforbindelse gemmes en krypteret kladde i samme fane i op til ét døgn. Genindlæs siden for at vende tilbage. Private trackeradresser, adgangskoder og nøgler indgår ikke i kladden. Du kan vælge **Glem kladde**.
- Efter en serverafbrydelse åbner du **Under klargøring og i kø** og vælger **Gennemgå og genoptag**. Et nyt job starter forfra med de gemte valg. Hvis den første mappe findes, kan du godkende en ny mappe, så delvise kopier bevares. Tidligere afbrudte job, der allerede har mistet deres filvalg i en ældre udgave, kræver et nyt filvalg.
- Under den færdige pakke vises eventuelle manglende bilag. Klargøring sender intet til en tracker.
- MediaSeed henter versionsnummeret til både login og upload fra serveren. Egne uploads har et synligt mærke i den kompakte torrentliste, når trackerens konto er bekræftet.

## 0.1.58 · Se klientens svar og sidste RSS-kontrol

På **Downloads** ser du, hvornår qBittorrent sidst svarede på en forespørgsel om køen, og hvilken VPN-profil der er valgt. Et manglende svar viser den seneste liste med en advarsel. En tom kø bliver kun bekræftet efter et gyldigt svar. Tjek VPN fra samme visning. Før du skifter eller afbryder profilen, kan du se konsekvensen og annullere. Medieplaceringen skal være skrivbar, og den valgte VPN skal fortsat være bekræftet ved start.

Under **RSS** viser hvert feed tidspunktet for seneste kørsel, om kilden kunne behandles og antallet af tilføjede torrents. Målingen overlever pause og genstart. En ændret kilde får en ny måling, når den er behandlet. Der gemmes ingen feedadresser eller adgangsnøgler i målingen.


## 0.1.57 · Lokale undertekster

Åbn **Konvertering → Bibliotek**, scan placeringen, og vælg **Undertekster** ved den ønskede film. Vælg et indbygget SRT-, mov_text- eller PGS-spor eller en ekstern fil med samme grundnavn, fx 'Film.en.srt' eller 'Film.en.sup'. Angiv kildesprog for umærkede spor. MediaSeed kan oversætte engelsk til dansk eller gemme SRT på det oprindelige engelske eller danske sprog.

Sammenlign billedbaserede spor med den aflæste tekst, ret eventuelle fejl og godkend. Kontrollér navne og dialog i forhåndsvisningen. Kun teksten kan ændres. Tidskoder kommer fra kilden. Opgaver bliver på serveren. Du kan lukke vinduet og genåbne **Mine undertekstkladder**. Kladder er personlige, opbevares i op til syv dage efter sidste ændring og kan kasseres særskilt. En oversættelse kan fortsætte fra afsluttede blokke ved genstart. En afbrudt billedaflæsning starter forfra.

Hent SRT-filen til din enhed, eller bekræft en ny fil ved filmen. Eksisterende filer og videoens spor overskrives aldrig. Ved navnesammenfald kan du vælge fx 'Film.MediaSeed.da.srt'. På skrivebeskyttede drev bruges **Hent SRT**. En ny sidefil kan kræve genindlæsning i afspilleren. Ufuldstændig timing og utilgængelige kilder afvises. Begrænsningerne er 10.000 tekstblokke, 4 MiB tekst eller 96 MiB billedspor.

Docker installerer Tesseract med dansk og engelsk samt en lokal sprogmodel ved installation og opdatering. Byggemiljøet skal kunne hente Debian-pakker, Python-pakker og [Argos Translate en-da](https://github.com/argosopentech/argospm-index). Modelarkivet kontrolleres med SHA-256 før udpakning. Ingen undertekster sendes til en ekstern tjeneste. Den medfølgende model er baseret på Jörg Tiedemann og Santhosh Thottingal, [OPUS-MT — Building open translation services for the World](https://aclanthology.org/2020.eamt-1.61/), EAMT 2020, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). MediaSeed udpakker de uændrede model- og ordbogsfiler samt kildeangivelsen fra Argos-pakken.

## 0.1.56 · Konvertér på en Windows-pc

Som administrator kan du åbne **Konvertering → Bibliotek → Windows-pc’er**, hente programmet, pakke det ud og starte `Start MediaSeed.cmd`. Windows 10 eller 11 x64 skal kunne åbne din HTTPS-adresse med et betroet certifikat. Første start henter og kontrollerer Python og FFmpeg i din egen profil. Brug den viste engangskode inden for ti minutter. Vælg fem minutters inaktivitet eller kør straks. Lad programmet stå åbent. Når du opdaterer, skal du blot hente og udpakke den nye version. Den beskyttede parring og uafsluttede overførsler genbruges på samme Windows-konto.

Vælg en pc til de markerede filer, og giv samtykke til overførsel af hele originalen pr. job. Serveren er standard og kræves til HDR og Dolby Vision. Pc’en bruger NVIDIA eller CPU til HEVC. Serveren kontrollerer filen og gendanner originalens øvrige spor. Kun en mindre, verificeret kopi kan blive udgivet. Beregn plads til to kopier plus 512 MiB på pc’en.

Efter 45 sekunder uden en klar og ledig pc kan en klar server tage et job, som pc’en endnu ikke har reserveret. En reservation bevares ved forbindelsestab. Start programmet på samme pc for at fortsætte. Overførsler genoptages fra sidste gemte blok. Afbrudt kodning starter forfra. Annullér et job i køen før omfordeling. **Fjern adgang** spærrer nøglen. Fjern også eventuelle lokale rester under `%LOCALAPPDATA%\\MediaSeed\\PC` efter afbrudt brug.

## 0.1.55 · Eksisterende bibliotek

Gå til **Konvertering → Bibliotek**, vælg en godkendt placering og eventuelt en undermappe. Tryk **Scan bibliotek**. Oversigten måler filer med ffprobe på serveren og viser den samlede bitrate og den særskilte videobitrate, når den er angivet i filen. Du kan filtrere, sortere og se filer, der mangler, er i kø, er sprunget over eller er konverteret. Hver scanning viser op til 10.000 videoer. Vælg en mindre undermappe, hvis listen er afkortet. Gentag en afbrudt scanning for at hente manglende målinger.

**Spring over** gemmer et fravalg pr. bruger og drev. Et serie- eller mappevalg gælder også fremtidige afsnit og kan fortrydes. Markér op til 25 filer, vælg placering, mærke og 20, 30 eller 40 Mbit/s, og send dem til den almindelige konverteringskø. Originalerne bliver liggende. Når output er kontrolleret, registreres det i databasen. Det gælder også efter rydning af historikken. Udskiftning af en kildefil kræver en ny scanning.

## 0.1.54 · Mediebiblioteker

Vælg Plex eller Jellyfin under Downloadmappe, vælg biblioteket, og bekræft mappen. Kræver administratoradgang i MediaHub 0.6.110 eller nyere, en fælles mediemappe og for Jellyfin en bekræftet API-nøgle. Det almindelige mappevalg virker fortsat uden integrationen. Upload → Færdig → Udgiv i mediebibliotek genbruger en færdig kopi eller lægger en kopi i det valgte bibliotek.

Under Downloads viser kvitteringen den største video i sættet. Serveren kontrollerer den færdige fil, anmoder om scanning og slår den præcise sti op. Med en aktiv Hub-session fortsætter kontrollen i baggrunden i op til 15 minutter efter scanningen. Log ind igen, hvis adgangen udløber. Gentag scanning genbruger filen. En fuld Jellyfin-scanning kræver et særskilt valg.

## 0.1.53 · Søgning med automatisk måling og fillister

Der vises som udgangspunkt resultater med mindst én oplyst seeder. Vælg 0 for at få alle med. Du kan sortere efter antal seedere, filstørrelse, antal leechere, titel og kilde i begge retninger. Kildeoplysningerne kommer fra søgepluginet. Den særskilte måling er et øjebliksbillede af, hvilke dele der kunne findes. Ukendt betyder, at tilgængeligheden ikke kunne afgøres.

Mål automatisk er slået til fra starten. Du kan slå det fra, inden du søger. Offentlige torrent-id’er undersøges gennem VPN i grupper på højst seks for den viste side. En gruppe måler i op til 16 sekunder plus opslag og opstart. Ingen mediefiler hentes, og ingen torrent føjes til køen af målingen. En igangværende måling kan fuldføres, når fanen skjules. Indstillingerne gemmes pr. bruger i denne browser uden søgeord eller filnavne.

Vis filer viser navn og størrelse, når metadata er tilgængelige. Der vises op til 512 poster pr. søgeresultat, og lange fillister angiver, hvor mange der er med. Private trackere måles aldrig i det offentlige netværk. Åbn listen manuelt for at hente metadata fra en tilknyttet tracker. Under Downloads åbner Vis filer den eksisterende fane med fremdrift pr. fil.

MediaVPN 0.2.45 giver automatisk måling og sortering af op til 10.000 offentlige resultater før sideinddeling. Ved en forskudt opdatering kan en ældre MediaVPN fortsat vise op til 500 sorterede resultater. Trackersøgningens eksisterende grænse på 50 svar pr. opslag er uændret.

## 0.1.52 · Tilgængelighed og lydkontrol

Under **Søg torrents** kan du vælge **Mål tilgængelighed** før tilføjelse. MediaSeed sender kun den offentlige torrents id til den verificerede MediaVPN-forbindelse. Deltagerne i det offentlige netværk kan se id'et. Målingen bruger højst 16 sekunder til kontakt med peers. Hentning af metadata og kontrol af VPN kan tage ekstra tid. Resultatet viser tidspunkt, varighed og observerede dele eller seedere. En måling er et øjebliksbillede. Private torrentfiler og ukendte plugins undersøges ikke. **Ukendt** og timeout lader dig stadig åbne den normale dialog. Målingen starter ingen download af indhold.

Under **Konvertering → Kombinér billede og lyd** kan du måle lyden tre steder i to komplette MKV-filer. Mindst to entydige målinger skal stemme inden for 45 ms. Ved uenighed viser dialogen hvor lyden skifter. Tavshed og gentagne signaler giver normalt intet forslag. En positiv forskydning afspiller det nye lydspor senere. Du kan vælge op til fem sekunder i begge retninger. Afspil et prøveklip fra start, midte eller slutning, før du bekræfter. Klippet er en midlertidig mindre udgave på højst ti sekunder. MediaSeed laver først den separate MKV-kopi, når du har bekræftet udgave og synkronisering.

MediaVPN 0.2.44 leverer målingen. Ældre installationer får besked om at opdatere. Analyse og klip bruger de medfølgende medieværktøjer på serveren og kræver ingen GPU.

## 0.1.51 · Fælles RSS-pladsbudget

Under RSS kan en administrator vælge ét loft for alle feeds i byte, MiB, GiB eller TiB. Loftet er slået fra, indtil du vælger det. Optaget plads i de godkendte midlertidige mapper og resterende downloads tæller med, også manuelle og pausede downloads. Loftet styrer nye RSS-job. Det afbryder ingen overførsel, ændrer ingen feedvalg og sletter ingen mediefiler. Den enkelte feedgrænse gælder fortsat.

Hvis en post mangler plads, vises antallet af manglende byte. Mindre job kan passere. Næste automatiske kontrol genprøver ventende poster. Ved ukendt størrelse eller utilgængeligt lager venter RSS på en sikker måling. SQLite gemmer reservationer før import, også hvis forbindelsen afbrydes eller MediaSeed genstarter. Filstørrelsen kontrolleres med torrentens metadata. MediaVPN 0.2.42 giver friske målinger i den administrerede installation.

## 0.1.50 · Opdatering efter aktive job

MediaHub kan nu vente på konverteringer, filflytninger, uploads og igangværende ændringer. Ved en VPN-opdatering tjekkes også aktive downloads. Hubben får kun antal og bruger den eksisterende integrationsnøgle til at underskrive forespørgslen. En kort reservation lukker for nye job under installationen og udløber automatisk, hvis Hubben forsvinder. Enkeltstående installationer kræver ingen ny konfiguration.

## 0.1.49 · Tilbage til køen

Ved udløb i en sikker browserfane kan den samme konto og rolle genoptage fanen, søgningen, filtrene, sidetallet og placeringen i op til 15 minutter. Visningen gemmes krypteret i fanen. Kø og VPN-status hentes på ny. Log ud for at fjerne visningen. Hvis browseren blokerer lagring eller Web Crypto, åbnes standardvisningen efter login. Brug MediaVPN 0.2.40 eller nyere for magnetlinks fra søgeplugins, der først slår en detaljeside op.

## 0.1.48 · Samme funktioner fra ny installation og opdatering

Åbn **Indstillinger → Browserudvidelse** på en iPhone og følg [Userscripts-guiden](docs/safari-userscripts.md). På computer kan du fortsat hente browserpakken. **Søg torrents** bruger qBittorrents plugins via MediaVPN 0.2.39 eller nyere. Vælg en verificeret VPN-forbindelse først. Deaktiverede plugins forbliver deaktiverede. Valg af søgeresultat åbner tilføjelsesdialogen, hvor du kontrollerer placering og bekræfter. Udgivelsen samler også de eksisterende rettelser til RSS, lydspor, konvertering og upload.

## 0.1.47 · Fælles topbjælke og sidefod

MediaSeeds hovedside og udvidelsesguide bruger MediaHubs ramme. Begge viser appens kørende version og har samme returvej til den tilknyttede Hub.

## 0.1.46 · RSS og VPN-status

RSS viser den aktuelle VPN-status. Vælg **Vis VPN-forbindelse** for at åbne forbindelsen. I feedguiden kan du åbne **Avancerede filtre** for at angive søgeord, størrelsesgrænse og trackerkrav. Ved redigering åbnes eksisterende filtre automatisk.

## 0.1.44 · Sprog i upload og browserudvidelse

Uploadformularen bruger kontoens sprog, også når formularen åbnes efter login. Udvidelse 1.6.1 og dens installationsside har nye engelske og danske tekster. Filnavne og andet brugerindhold bevarer deres oprindelige tekst.

## 0.1.31 - NAS og lokal disk samtidig

NAS-placeringer fra MediaHub accepterer nu den afgrænsede `files`-undermappe.
Den lokale disk, eksisterende lagerplaceringer og standardplaceringen bevares;
NAS'en bliver et ekstra valg til torrents og RSS. Eksisterende torrents flyttes
ikke. Både nye installationer og opdateringer bruger samme validering uden
ændring af gemt konfiguration, credentials eller mediefiler.

Opdatér også Core til 0.6.64 for at aktivere NAS-skrivecache uden at fjerne
eksisterende app- eller Windows-tilknytninger. Apps, som bruger NAS'en, skal være
stoppet under den første cacheændring; Windows-delinger genoprettes automatisk.
Automatiske tests kontrollerer begge diskvalg og afviser skrivning, når NAS'en
forsvinder. Produktions-NAS'en er ikke ændret eller fysisk verificeret her.

## 0.1.28 - beholdte filer seeder uden stopgrænse

Når automatisk oprydning er **Aldrig**, stopper seeding ikke længere ved ratio
eller efter 49 timer. Filerne kan seede, indtil du selv stopper eller fjerner
torrenten. Valgte oprydningsregler beholder deres egne tids-/ratiomål.

Nye starter klargøres med ubegrænsede native stopmål før aktivering. Opdateringen
fjerner også gamle stopmål automatisk og idempotent, inklusive installationer
uden tracker-konto og lister over 500 torrents. Brugerstoppede torrents genoptages
ikke automatisk ved opdatering; Start genoptager dem med ubegrænsede stopmål.
Ingen nye dependencies, MediaVPN-opdateringer, mounts eller credentials kræves.
Browserudvidelse 1.3.1 og appens hjælpetekster forklarer den ændrede adfærd.


## 0.1.27 - saved RSS address in the editor

Administrators see the saved feed URL when editing a feed and can change it directly. The private URL is fetched only for the editor, with administrator access and no-store caching; feed lists still omit it. Existing stored feeds work without migration or new requirements. Blank URL updates continue to preserve the saved address. Synthetic API/UI tests cover fresh and older stored feeds, replacement, blank edits and access control.

## 0.1.26 — guided workflows and responsive observations

Torrent imports and RSS editing use two steps with retained drafts, a fixed footer and one scroll area. Multiple torrent files, approved storage destinations, existing cleanup rules and account themes are preserved. RSS accepts the same optional cleanup policy as manual imports; missing policies in older saved feeds mean no automatic removal. Existing downloads are not changed. A feed import whose cleanup cannot yet be armed remains paused and reports that state.

Internal HTTP connections are pooled. Concurrent read-only identity checks share an in-flight request, with no authorization TTL; writes check identity independently. Torrent rows remain visible during connection failures with an age notice, while current traffic and VPN readiness become unavailable. Tracker totals retain their last successful sample and a stale label. Previews enqueue bounded hash-verified metadata work and show the counted download alongside the projected ratio.

Extension 1.3.0 adds **Open in MediaSeed** and **Open RSS feed in MediaSeed** alongside direct addition. Draft handoff uses memory/events, never private parameters in the app URL. An open app dialog rejects another import. Login failures preserve the extension draft for a deliberate retry. Reload the installed extension after replacing its files.

No new host packages or container permissions are required. These source changes apply to fresh installs and upgrades without changing VPN assignments, credentials or media. Tests use synthetic clients and an isolated Chromium; live VPN/tracker timing is not measured.

mediaseed 0.1.24 preserves keyboard focus and open row menus during automatic refresh. RSS background reads no longer overlap, and late responses cannot replace newer feed/account state.

MediaSeed 0.1.19 adds a compact add dialog with automatic batch ratio preview, lazy torrent details, estimated credited upload per torrent/feed, downloaded-only RSS history in a paginated popup, zero-seeder rules and stable tracker names. See [behavior and upgrade notes](docs/torrent-and-feed-ux.md).

MediaSeed 0.1.18 reduces ratio discovery to ten sorted results per ten-minute interval by default, with a configurable 5–60 minute interval, persisted scheduling and smaller batches after oversized responses. See [ratio discovery](docs/ratio-scout.md).

MediaSeed 0.1.17 balances the workspace to the MediaHub Apps width, aligns icon navigation with the Hub, standardizes route/transfer SVG icons and adds a configured return-to-Hub link. Actionable status, automatic activity and compact RSS/tracker editing remain. See [behavior and upgrade notes](docs/responsive-workspace.md).

MediaSeed 0.1.8 adds poster rows, tabbed torrent details, account-ratio preview and optional RSS title/size/badge filters with retained decision history. See [workspace behavior, upgrade and verification](docs/rich-workspace.md).

Browserudvidelsen findes via **Browserudvidelse** i appens topbjælke eller `/static/extensions.html`. Siden genkender browseren og tilbyder Chromium-/Firefox-pakker samt Safari-kilde. Se [installation og tilladelser](browser-extension/README.md). Byg pakker med `python browser-extension/build.py` efter ændringer i udvidelsen.

The connection panel above the app tabs shows MediaSeed → MediaVPN → Internet,
the observed VPN country, public IP, forwarded port and latest check time.
Binary streams follow measured qBittorrent transfer speeds: green upload moves
toward Internet; blue download moves toward MediaSeed. Simultaneous transfers
use separate lanes, and idle traffic stops both. Each lane uses one continuous,
gap-free binary strip. Twelve characters move past every 2.4 seconds, then fresh
random bits replace only the offscreen part so the visible text stays aligned
at the animation boundary. Motion also requires a verified VPN route with
downloads enabled. Missing or invalid traffic measurements stop
the streams, independently of connection readiness, after at most 30 seconds.
A failed VPN request or missing VPN refresh for 30 seconds clears connected
state. Reduced-motion preferences replace motion with static binary text.
Country comes from MediaVPN's provider geofeed match for the current public IP;
missing location is unknown, never guessed from profile names or generic GeoIP.
Country geolocation does not prove physical location.

The signed-in page polls `/api/dashboard` every five seconds. A single bounded
torrent read supplies the list, traffic and queue counters alongside fresh VPN
status. Client version refreshes in the background every five minutes and local
storage every minute. Slow auxiliary reads cannot hold up the dashboard, and
failed client reads remain distinct from an empty torrent list. Action checks
and VPN readiness are never cached; additions, start and stop refresh the list
directly, with stale list responses prevented from overwriting a newer result.

Independent seedbox application for MediaHub, inspired by FjordSeed's separate-app model. This repository is an early preview, not a replacement for the existing Seedbox installation.

## Implemented

- Verified MediaVPN integration with live tunnel/interface/forwarded-port gates and restricted machine RPC. No Docker socket or VPN keys in MediaSeed. VPN stop closes the start gate and stops its managed client; namespace changes recreate the client using preserved named volumes.
- NordicBytes RSS automation: feeds are paused by default. Explicit activation requires verified VPN. Native qBittorrent RSS fetches inside the tunnel; publication dates, fixed tracker download URLs and durable SQLite intent/history gate automated stopped import and subsequent start. Ambiguous imports are not automatically retried. Existing user-paused torrents are not resumed. Currently only NordicBytes HTTPS feed/download endpoints are supported; other sources remain saved but cannot activate.
- Shared native queue with maximum eight active downloads and RSS priority for new RSS imports, plus source filtering and queue counters. RSS origin is stored as a category. Pause/deletion of a feed never deletes its torrent data.
- Cached NordicBytes account statistics refreshed at most every five minutes, including ratio/upload/download/bonus/warnings; remote private fields and credentials are excluded.
- Automatic tracker poster lookup for exact infohash matches. Only approved TMDB image hosts are fetched without tracker credentials. Authenticated local cache: 2 MiB/image, 64 MiB total, 24-hour refresh and seven-day cleanup. Missing/mismatched posters do not produce guessed artwork.
- Torrent details show fresh exact-hash tracker benefit evidence (freeleech, double upload, featured/internal/refundable) when supplied by NordicBytes. Evidence expires after five minutes; it does not invent Green-credit or tracker-accounted ratio.

Remaining FjordSeed parity includes selected-badge RSS filters, durable Green-credit accounting, detailed benefit/ratio previews, verified archive moves, generic tracker support and generic installation/SSO provisioning. TCP relay and country/profile-generation UI remain MediaVPN follow-ups. These features are not implemented by this release.

In managed SSO mode, opening MediaSeed automatically starts MediaHub login when
the app session is missing. An active session at the configured hub origin logs
in as the same user without another password prompt. Denied access or an
unavailable hub displays an error without a redirect loop. No first manual app
login is required; standalone login remains available outside managed mode.
Set `MEDIASEED_HUB_BROWSER_URL` to the public HTTPS hub origin when it differs
from `MEDIASEED_HUB_URL`, which remains the verified server-side identity endpoint.
An app domain saved in MediaHub settings becomes the registered opening and SSO
callback origin together. MediaSeed reads it over verified TLS and accepts only
its local host and that current domain. Set up domain DNS, HTTPS and proxy
routing first, preserving the original Host header. Reset restores the local
HTTPS origin.

- Independent FastAPI runtime, SQLite account database and static application UI.
- Administrator setup, Argon2 password storage, expiring HttpOnly sessions, CSRF protection, login throttling and strict host/origin checks.
- Authenticated qBittorrent 5 API adapter: bounded torrent count, stopped torrent addition, gated start, stop and removal without deleting downloaded files. Starts require fresh MediaVPN verification.
- No dependency on MediaHub Core, Agent or FjordVPN. No Docker socket in the application container.
- Downloads UI with search, status filters, sorting, speed/ratio/seeding-time display and a detail dialog for files, tracker hosts and peers.
- Per-torrent ratio configuration with 49-hour seeding limits, and explicit early-stop confirmation when neither ratio 1 nor 49 hours is reached. Torrent removal always preserves files.
- Independent RSS and NordicBytes account configuration: create/edit/remove, relative folders, feed start timestamp and ratio goals. Feed URLs/passkeys and API keys are not returned to the browser.
- Tracker search: select a saved NordicBytes account, search releases, and import a selected torrent file directly into qBittorrent in stopped state with a ratio goal and 49-hour seeding limit. The API key and private download link stay on the server. Only HTTPS downloads from NordicBytes are allowed; redirects and oversized responses are rejected. Starting requires fresh MediaVPN verification. Other tracker providers are not implemented.
- Manual addition: Downloads > Tilfoej torrent offers magnet links or a selected/dropped .torrent file (maximum 4 MiB), plus a ratio goal. Dropping one .torrent file anywhere on the signed-in page opens this dialog with the file selected; upload still requires confirmation. Choose **Tilfoej og start** for immediate VPN-gated start, or **Tilfoej paa pause** to wait. The list refreshes directly after import even while a full status poll is running. Viewer accounts cannot add files. Both paths preserve the ratio goal and 49-hour seeding limit. Start is validated by MediaSeed and again by the MediaVPN controller immediately before delivery to qBittorrent; paused addition remains the API default. Magnet metadata can remain pending while the client has no Internet access; this is reported separately from completed addition. No arbitrary HTTP torrent URLs or magnet external file sources are accepted. Uploads are not saved in the app data volume; qBittorrent validates the torrent contents.

Source credentials are stored in the private SQLite database, not encrypted at rest. Protect the data volume and its backups. Use only synthetic credentials in this preview until the encrypted credential store is integrated.

## Preview

Run `docker compose up --build` and open `http://127.0.0.1:18800`. Compose starts MediaSeed and a real LinuxServer qBittorrent client with persistent configuration and shared local downloads. A one-shot initializer generates a separate internal password, protected by file permissions, without printing it. Existing client configuration is never overwritten. The first local visitor creates its administrator account: do not expose a fresh instance to other users before setup. Behind HTTPS, set `MEDIASEED_BASE_URL` to the exact external origin before starting.

For local development: install this package and run `uvicorn mediaseed.app:create_app --factory --host 127.0.0.1 --port 18800`. Set `MEDIASEED_DATA` to a private, disposable local directory. Tests use a synthetic qBittorrent transport and never start downloads.

## Local LXC storage

No external disk, NFS share or manually configured mount is required. Compose automatically creates independent `appdata` and `downloads` volumes under Docker's data directory on the LXC disk. The image initializes their directory ownership for UID 1000. These volumes persist across application recreation; do not use `down -v` unless intentionally deleting app data.

`GET /api/storage` reports real local download-volume capacity and write access after login; the Downloads screen shows free space. Downloads share the capacity of that underlying filesystem, so filling it can affect the LXC and other apps. A warning appears below 2 GiB free. This is not a quota or a download admission gate: torrent execution remains disabled pending the VPN supervisor.

For a private LAN preview set `MEDIASEED_BIND` to the LXC address and `MEDIASEED_BASE_URL` to `http://<LXC-address>:18800`, then start Compose. Keep it off the public tunnel and perform administrator setup on a trusted LAN. `MEDIASEED_PORT` changes the external port. This does not add the app to MediaHub's App Store yet. Optional external storage and torrent-runtime migration are separate follow-up work.

The adapter reads `MEDIASEED_QBIT_URL`, `MEDIASEED_QBIT_USER`, and `MEDIASEED_QBIT_PASSWORD_FILE`. Compose configures these automatically using private `clientconfig` and `clientsecrets` volumes. qBittorrent has no published ports and only an internal Docker network, with no Internet access. `/api/client` proves authenticated connectivity and reports the actual client version. This installs the client, but does not enable downloading: a verified VPN runtime remains required. Never attach the client to an Internet-enabled network to bypass the gate. Preserve all four named volumes during updates and rollback.

## Before replacing Seedbox

## MediaVPN Integration

Use the opt-in compose.vpn.yaml overlay with MEDIASEED_VPN_URL and MEDIASEED_VPN_TOKEN_PATH. Provision a protected copy of MediaVPN's integration token, readable by UID 1000, on the app host. Mount only that file read-only; never the VPN data directory or Docker socket. This only makes MediaVPN available as a choice; it does not select or attach it. In MediaVPN, start a Proton profile with NAT-PMP port-forwarding enabled. In MediaSeed > VPN, explicitly select MediaVPN and a profile, then choose **Gem VPN-valg**. Readiness requires a fresh verified tunnel, assigned port, correct VPN namespace and tun0 binding. Start is checked again server-side for each operation. The old isolated client is retained stopped for rollback; do not run it concurrently on the shared configuration volume. Do not run Compose up for the qbittorrent service after attachment.

The saved VPN choice belongs to MediaSeed. A new installation or an upgrade from the old implicit integration starts with no selected provider and downloads blocked; visiting the VPN page only discovers profiles. Previously explicit choices persist across restarts. **Frakobl MediaVPN** closes the local download gate, disables the controller and removes only the attached client container with volumes preserved. The VPN profile itself stays running and its keys are untouched. MediaVPN can then be uninstalled without uninstalling MediaSeed. If the controller is unavailable, disconnection remains pending and retries after restart; the app never falls back to direct Internet access.

For an existing implicit deployment, take application/database/Compose backups, stop and detach the old attached client using the controller's `enabled:false` operation, and verify it is absent after upgrading MediaVPN. Keep qBittorrent configuration/download volumes and the isolated original client. Do not silently import the controller's old enabled flag as MediaSeed's new choice.

MediaVPN owns the attached client and synchronizes its port after tunnel changes. Native queueing is limited to eight downloads. Stopping the seedbox does not delete torrents or files. Automatic RSS, tracker account refresh, covers and complete FjordSeed/FjordVPN parity are still pending. An installed integration is not a completed first-time installer or independent network-leak certification.

The migration is not complete. Required next steps:

1. Extract the existing fail-closed VPN supervisor and approved storage checks into this application. A shared Gluetun network alone is not a complete replacement for those checks.
2. Add a private Gluetun/qBittorrent Compose project, interface binding, fresh tunnel verification, port-forward synchronization, namespace recreation and stop-on-failure behavior. Starting torrents is rejected until that gate exists.
3. Move existing RSS, tracker, retention, uploads, VPN profile/location and diagnostic workflows with focused regression tests.
4. Add scoped MediaHub managed login, manifest, install/update lifecycle, and links. Local login must continue to work without the hub.
5. Rehearse opt-in migration with disposable data, test desktop/mobile UI, backups and rollback; only then switch the beta installation.

No production service, beta account, torrent, download, VPN key or shared storage is changed by this repository. Do not connect the adapter to the existing live qBittorrent during preview: stop/remove are real operations.

`/healthz` reports application process availability only, not VPN protection or torrent health.

## Verification

For a VPN-enabled installation, upgrades must include both `compose.yaml` and `compose.vpn.yaml` and the existing trusted `MEDIASEED_VPN_URL` / `MEDIASEED_VPN_TOKEN_PATH` operator variables. Omitting the overlay recreates the app without the machine token and closes its VPN gate; do not treat the standalone preview command as an integration upgrade.

The opt-in scripts `tests/verify_runtime.py` and `tests/verify_rss_runtime.py` run inside the installed MediaSeed container. The first checks live VPN/native RSS/queue readiness using a disposable account without changing the live account. The second uses synthetic RSS metadata and a tracker-free one-byte torrent, starts only its exact generated hash, proves restart-dedup, and removes only that test torrent without deleting files. It does not activate live user feeds or prove a real provider feed download.

`pytest tests -q` tests independent setup/login/logout, CSRF, host/origin rejection, filtered torrent reads, invalid hashes and the disabled start gate. Real VPN operation, Compose build and full feature parity are not covered by these tests.

See [FjordSeed feature checklist](docs/fjordseed-feature-checklist.md) for the explicit remaining scope. Browser checks cover source creation/editing, masked credentials, search, torrent details and responsive layouts with synthetic data; no real VPN or tracker account was contacted.

Automatic cleanup for new manual imports is documented in [automatic-cleanup.md](docs/automatic-cleanup.md). It defaults off and supports time, ratio, both/either goals, torrent-only removal or explicit file deletion, and cancellation under Details.

Managed MediaHub Overview uses `GET /api/hub/overview` with a short-lived, package-bound SSO bearer scoped to `overview`. It rechecks hub session and app role, returns the existing bounded dashboard snapshot and cached tracker statistics, and never fetches tracker APIs on demand. API keys, account URLs and usernames are excluded. The bearer does not create an app login or authorize torrent changes.

MediaSeed shows private tracker account cards on Downloads and under Trackere for roles with tracker access. NordicBytes account totals include ratio, upload/download bytes, buffer, seeding/leeching counts, shards/bonus, seeding size, releases, hit-and-runs and warnings. These are tracker-wide totals, including other clients. The cards show the successful fetch time, preserve unknown fields as unknown, and clear totals on errors. Visible signed-in pages read the existing cache once a minute; the provider cache remains five minutes. No API keys are displayed in the cards.

NordicBytes Green credit is included in local seeding goals, manual early-stop checks and automatic cleanup. The torrent list and Details show credited versus raw upload/ratio, the 24-hour publication period plus a 30-minute safety margin, pending/history estimates and verified tracker bonus flags. See [tracker-credit.md](docs/tracker-credit.md) for accounting, conservative unknown handling and rollback behavior.


### Download folders and mounted media storage

The Add torrent dialog selects a storage location and browses existing subfolders for both magnet links and torrent uploads. The storage footer reports each location's own filesystem capacity and availability, without adding capacities from folders on the same disk. Read-only and missing storage stays visible; submission requires a writable existing directory. Symlinks and traversal outside a selected location are rejected.

Standalone installs keep `/downloads`. A managed MediaHub update adds its operator-approved media/download bind mounts at `/downloads/media/<storage-id>` to MediaSeed and qBittorrent, and supplies `MEDIASEED_STORAGE_ROOTS` as a JSON list of `{id,label,path}` objects. MediaVPN receives the corresponding trusted host/container mapping through `MEDIAVPN_MEDIASEED_STORAGE`; it verifies both consumers before reusing those binds. These are administrator provisioning settings, not browser-supplied host paths. Existing local volumes, media files and host permissions are retained. Apps need write permission on a target to offer it as a destination.

RSS feeds use the same approved storage locations and existing-folder browser as manual imports. Each feed stores its location ID and relative folder, supports spaces and Unicode names, and revalidates write access when saved, enabled and imported. Missing/read-only storage blocks the feed rather than falling back to local downloads. Editing a feed changes future imports only; existing torrent data is not moved. Legacy local feeds retain their previous destination until explicitly edited.

### Multiple torrent files (0.1.10)

Add torrent accepts multiple files in the picker or a page drop. Additional picks/drops append to the current selection and preserve its folder, ratio, cleanup and start/pause choices. Remove individual files before adding. The selection accepts at most 100 files and 64 MiB total, with the existing 4 MiB limit per file. Exact filename/size/modification-time duplicates are ignored; invalid files are skipped with an explanation.

Files are sent sequentially through the existing authenticated, CSRF-protected single-file upload endpoint. Every file keeps its own pending/adding/added/error status. One rejection does not stop the rest. The batch dialog stays open with a completion count; submitting again sends only unsuccessful/new files, never those already confirmed as added. A lost response is shown as unconfirmed and requires checking the torrent list before an explicit retry. No automatic upload retry is performed. Start still requires a verified VPN, and each request revalidates storage and policy on the server. Individual ratio previews remain available for a one-file selection.

The feature works on fresh installs and updates without new dependencies or schema migrations. Updating only MediaSeed activates it; Core and MediaVPN versions remain independent. Validation uses synthetic files/transports, including partial failure and retry, plus isolated Chromium checks of the real dialog at desktop and mobile widths. No real torrent download or live runtime change is part of this validation.

### Theme-colored tab icon (0.1.11)

The image Content Security Policy permits the generated SVG data favicon, so local theme choices and inherited MediaHub appearance update the browser tab icon. Script, style and connection policies remain same-origin only. Applies on fresh installs and ordinary app updates without configuration or database changes.

### Cached source builds (0.1.12)

The Docker build extracts a stable manifest of runtime and build dependencies from pyproject.toml in a separate stage. Release versions, static assets and application code do not change this manifest. Unchanged dependencies can therefore reuse their installed Docker layer. Dependency changes invalidate that layer automatically. The application package is installed separately with --no-deps --no-build-isolation --no-index using the already installed build tools, preserving package metadata and bundled assets without dependency downloads during that step.

This applies on fresh installs and upgrades through the existing source update path; no new files, packages, mappings or migrations are required on the host. The first build creates the new cache layers, and later builds benefit while those layers remain cached. User configuration, credentials and data mounts are unchanged. Real update timing depends on cache availability, downloads and host capacity; it has not been benchmarked on the running server.


## Existing files and file checking

Authenticated torrent details show the download folder only when its client path belongs to an operator-approved storage location. The general torrent list continues to omit private host paths. Existing configuration and media are not migrated or moved.

Use **Check files** from a torrent's action menu or its Files tab. Confirmation pauses the selected torrent, verifies its paused state, and requests qBittorrent's checksum recheck. It does not start downloads, remove files, or claim the asynchronous check has finished. Start the torrent manually afterward if missing pieces should be downloaded. A failed or interrupted request is not automatically retried.

When reusing existing data, add on pause and choose the exact folder expected by the torrent's file layout. A matching filename or byte count does not prove matching checksums. The file list shows the client's latest observed progress, which may be stale until a recheck completes.

The MediaVPN-backed runtime requires **MediaVPN 0.2.18+** for the narrowly scoped recheck RPC. Update MediaVPN separately before using this feature. Older installations receive a concrete upgrade message before any torrent is paused. Standalone preview uses the existing internal client API. Fresh installs and upgrades use the same additive routes and storage validation, preserving credentials, torrent metadata, cleanup settings and files.

Download and checking queues are separate qBittorrent preferences: the managed default is eight active downloads and one active file check. Settings now allow 1–100 simultaneous downloads. The selected value is verified against the client and preserved by MediaVPN across reconnects and restarts; the checking limit remains unchanged.


## Torrent list and storage display (0.1.13)

Choose 10, 25, 50 or 100 torrents per page. Search and source/state filters apply before pagination. Sorting supports name, progress, credited ratio, size, added/completed date, transfer rates, remaining time, seeding time, uploaded bytes, seed count and state, with ascending/descending direction. Missing values and unknown ETA sort last. Page size and sort preferences are browser-local, and page boundaries are clamped after refresh/removal. The existing 500-torrent bounded observation remains explicit in the queue summary.

Download queue settings read the client's actual configuration rather than a hardcoded display value. The dashboard reuses the queue observation for up to 60 seconds; saving settings verifies and refreshes it immediately. MediaVPN 0.2.18+ provides an authenticated dedicated queue endpoint instead of exposing arbitrary qBittorrent preference writes. Viewer accounts cannot change settings.

Storage is in normal document flow above the footer. Capacity shows used/free/total for the filesystem, and locations sharing the same device are grouped. Local downloads commonly share the LXC system disk with the OS, image layers and app data: that filesystem's used space is not the download directory's size. Files are not moved or deleted by this display change.

MediaSeed 0.1.20 adds tracker-wide upload/download totals and cached account ranks to the Downloads summary. The tracker view links to the official rank table; promotion thresholds are not guessed.

MediaSeed 0.1.21 makes rank requirements compact and keeps the rank dialog open across automatic tracker refreshes.

MediaSeed 0.1.22 aligns the add-dialog columns and gives the central tracker status card more width while the side cards retain their natural height.

MediaSeed 0.1.23 processes bounded RSS batches independently of cover and tracker background jobs, preserving feed settings, history and the native download queue.


### Navigation follows MediaHub

The app shell uses MediaHub's theme-dependent dock and top-navigation geometry,
active colors, icon framing and stroke weight. Edge Signal decorations only apply
to Edge Signal. Legacy app tabs no longer override the shared navigation. Managed
accounts inherit MediaHub appearance and navigation; explicit per-app overrides
remain available, with Follow MediaHub restoring inheritance. Updated CSS/JS URLs
invalidate old cached shell assets on upgrade; no settings migration is needed.

Local isolated-browser verification compares computed dock/topbar styles with
MediaHub's actual frontend CSS for five looks, and checks all five navigation
layouts at 320, 1440 and 3840 pixels. No live deployment is implied.


RSS imports retain a durable pending start until cleanup preparation and VPN
verification succeed. Restarts resume pending starts without reimporting the
file. Editing, disabling or deleting a feed cancels its pending starts; a later
manual torrent pause is preserved after the automatic start has completed.
The pending-start table is created idempotently on fresh installs and upgrades.
Existing completed import history and user settings remain unchanged.

The file/magnet and RSS forms no longer ask for a separate stop ratio. Retained
torrents seed without an automatic ratio or time stop; ratio inputs appear only
for cleanup modes that actually use a ratio target.


### Combine higher-resolution picture with better audio (0.1.43)

Open **Konvertering → Kombinér billede og lyd → Analysér film og serier**.
The bounded scan reads up to 80 completed torrents and 240 MKV videos across
approved storage, including episodes and torrents previously considered for
space-saving conversion. No media is modified by analysis.

Suggestions require an exact title/year or series/season/episode match and
matching edition markers. The picture source must have strictly higher width
and height without losing HDR, Dolby Vision or bit depth. A donor audio track
must have a known matching language and improve channels, losslessness or
measured Atmos support without regressing any of those properties against any
main track in that language. Equal resolution, equivalent sound, commentary,
unknown language, incompatible frame rate/runtime/chapters and different cuts
produce no suggestion. Release labels alone never establish audio quality.
Conservative matching can omit usable pairs; it does not attempt to judge
subjective mastering or infer different language titles refer to the same film.

Choose a proposal, select writable storage and explicitly confirm the same cut
and checked audio synchronization. Matching duration is not proof of sync;
check beginning, middle and end. An optional fixed delay is supported, but
speed changes, different edits and progressive drift are not repaired. There
is no automatic deletion. Both source torrents remain protected from moving,
checking, renaming and deletion while a job is pending; errors keep that guard
until cancellation. Source seeding and cleanup settings remain unchanged.

Mux jobs appear in the existing queue/history and copy compressed streams with
MKVToolNix. They preserve the picture source's existing audio, subtitles,
attachments and chapters, adding the donor track as default. Full video and
donor-audio stream hashes, metadata checks, input fingerprints and a durable
receipt gate atomic publication. Failed/cancelled jobs never replace either
original. Completed combinations are not suggested again while their output
exists. The new copy can be handed to the upload draft with both source credits.

The app image already installs ffmpeg, MediaInfo and MKVToolNix. Fresh installs
and normal MediaSeed image updates prepare `/data/mux-state` automatically;
existing configuration, credentials, media and jobs are preserved. No GPU or
converter-worker update is needed for muxing. Missing tools/storage yield a
specific prerequisite. Pending metadata and mux jobs resume after restart;
only one app mux runner writes at a time. An older app must not be used to
process pending mux jobs: finish/cancel them before a downgrade.

Validation uses synthetic transports and generated media, including actual
stream-copy/hash verification, automatic queue publication, both-source guards,
permissions, fresh/legacy initialization and desktop/mobile browser flows.
It does not certify synchronization of a user's real movies or physical Atmos
playback equipment. Tests: `tests/test_conversion_mux.py` and
`tests/verify_mux_browser.cjs`.

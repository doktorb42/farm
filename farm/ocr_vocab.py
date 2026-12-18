"""Words the bot looks for on screen plus common English ones (W2, 14.12): RapidOCR glues
words together ("claimbonusreward", "dangerlurks"); gpu_ocr.split_glued cuts a token only when
it is made of these words entirely. Built from the bot's own string literals."""
WORDS = frozenset("""
abort about above abs accepted account achievement action activate activated activation active
activity actual add adti after again against age agent agnetlc agnettc aii ail aim akhan alarm
alert all alliai allian alliance allianceannouncement alliancelogs alliancemembers
alliancetechs alliancetp allies allowed ally allymission also always ambiguous among an analiza
analyse analysis anchor and another any anything anyway apoca apocalypse appended are area
areaexploration around arrival as ascii aspect assembly assist astype asure at at' atak ataku
atlas attack attacked attackfrom attacking attacks attempt attempts auto autohelp automatically
autoteamup available avatar awaryjnie awatar away back background backspace bad badania badge
badges bak baniak bar base batch battle baza bazy be been before being below beside best
between bez bilet binding bitwy blacklist block blood blue bodies body bold bonus boo bool
boomer boomers bot both bottom bounding bounties bounty box boxes boy brak breaks btn bubble
budowa buff buffeffects buffinfo buffs bundle busterday button buttons buy by cache calendar
calibration call callers can can't cancel cannot canyon capacity capture capturebuff card
card's cards carousel case cdoktorb center center's centre ceny challenge chance chances
changed changing chat check checked chest chests chick chopper choppera choppers chosen
chronicles cien cienia city cjiif claim claimall claimed clam clash clean clear click clicked
client clipboard clock close codziennie cofam cog coin collect collectable collected colors
colour column combat comes command common complete conf config configure confirm congratulation
congratulations connection connectionerror consolas construction constructionqueue
contactsupport content context continue contract conversation coordinate copied copy count
counter counters counts course creep crollbar crop csv cur curdi current cut cute cyfry czacie
czas czasu czat czatu czekam czerwona czerwono czerwony czwartek dail daily dailyfreebies
dailysale dall dally damage danger dany dark darmowe data datetime datki day day's days deal
dealt declined dedup defeat defend defense delete deploy details detect detectable detection
develop development diacritics diagnostics diagnostyka diamenty diamond diamonds did different
difficulty digits dir disabled disconnect disconnected discount discovery dismiss dispatch
display displayed distinctive distress dmg dmgd dmgdea dmgtaken dml dni dnia do dobre dodaj
dodane does doktorb dole dominator don don't donate donation done dot dots dotyczy double down
dqi drewno drl drop duel duration durations during dwa dzien dzienne dziennie dziennik
dzisiejsze each earn ecf ecli edge edytuj effect ekran ekranu eksploracja electricity else
emoji empty encoding end ended ends endswith enemy english enter entry equalize equipment error
escape escort escorting escorts even event eventcenter events events' eventy every everything
exc exchanged exclusive exclusivebuffs exclusives execution exp explanation exploration
explorationexpert explorationreward explore explored explores extra eye eyes face failed fails
failures false far farm farml farmland farmy fault favorite ffffff field fight fights file fill
find finish finished finishnow first flags flat float fmt focus folder folderze font food for
force forces forget form formation found fps fractions fragment fragmentem frame free
freeattempts freebies frenzy fresh friday friend friendpost friends from fromtimestamp fuel
fuel' full fully functools further fury fury' furylord furylorda game game's gap garrison
gather gathered gatherer gathering gathers gdy get gifts gifts' glued glyph gnaas go gold good
got gpu gra gracza graficznej graphics green grey grim group gry gurd hand hands handshake
happened has have header heading headings headquart headquarters heal healing height helmet
help helped her here hero heroe heroes heroesrally hide him his history hold holds holyy holyyy
home honorary horizontal hospital hot hotevents hour hours house how hunt hurry hvau i'm icon
idle idlereward if ignoreall ignoring iitinue ile image img implementation important in
increase increased inf info initially initiallycaptured injured injured' inne innego inner inny
innych innym input inside instantlyreplenish int intel into invite invited is isz it it's item
items its itself jackpot jak jedzenie jerrycan jest jeszcze join joined jolly json jsonl jungle
just justify jutro kadr kalibracja kalibracji karcie karta kciuk keep kept kernel key keys khox
kilka kill killreward kills kind kinds klatek klatka klatki klikam kmb kmgb know koniec konto
kopiuj koszary kramcr krok kroki kropka kropki kupione kursor lab label labels lambda land
landmark landmarks lang language languages last launch launched leading leave leaves leczenie
left legend len less let's level lewo liczby licznik licznika limit limited limitu line lines
link linku list lista lists listy litery little live loaded lock locked log logged login
loginstreak looked lose losses lost lower lub lucky lum lumber lumberya lumberyard lupa lurks
lvl magazyn magazynie magnifier magnifier's mail mail' main manage manual many map mapa mapie
march marches mark marked marker's marszu massive massiveresource match matched max may me mean
means medal medical medicalaid melee members menu message messages miasta miasto miecze miejsc
miejsca miejsce mill milliseconds min mine mines minimized mining mins minutes misja misje
missing mission missions more most mota mouse move msg much must mustbuy muted my myintel
myprofile myszki mytroops mytruck nagrane nagrania nagranie nagrody nagrywanie najpierw name
name' napisie nasza nazwa near nearby network networkerror never new newer newest newline
newrecord next nic nick nie nieaktualna nieaktualny nieczytelny niedziela nieodczytany
niepoprawne niepoprawny nierozpoznany nieskalibrowany nieudane nieznana nieznany
niezweryfikowane niezweryfikowany nigdy nnn no noallianceannouncement nobody nojoin non none
normalize not note nothing notice notices notification now now' nowe nowego nowych npaliwo
nprzyspieszenia nsew nswe nue number numer o'clock obok obraz obrazek obrazu observations
obserwacja obszar obszaru obtain occupied occupy oclock ocr oczy odbieram odczyt odczyta
odczytanego odd oddalona odebrane odebrano odmowa odniesienia odp odznaka of off offset often
oil okien okienkach okienko okna okno old omg on once one only onnxruntime ontinu onto ool open
opened opens operator operator's operatora options or orange ordered ostatnia ostatniego
ostatnio other others otwarcie otwarta otwartego our out over own owner pack padx pady page
paged pagefile painted paliwa paliwo panel panel's param part parts pasek pass password paste
path pause paused pay peace peaceshield peak per perfect personal personalintel personalmission
peva piaskownica piaskownicy pick picture piece pieces pierwszego pinezce pinezka pixels place
places plain plan player's players players' plik plunder plundered plunderothers plunders png
poczta podaj podobne podsumowanie point points pojedynczo pola pole polecana polish polski polu
pomagam pomijam pomoc ponownie pool poproszony popup popup's possible post postaci posts pound
pow power powtarza powtarzam poziom pracuje prawo pre preparedness president press pressed
prezenty price priority private privatecha problem proc profil profile profile's proporcjach
proporcje provider przeciwnika przed przedmiot przedmiotu przerwane przerwany przewijanie przez
przy przycisk przycisku przyspieszenia przywracam pulsuje punkty purchase purple puste pyta qqo
quality query queue quick quota quote r'wstrzymane radar radar's radary rajdy rallies rallies'
rally rankings ranni rapid rapidocr raport raporty rare rate ratio ration raw raz read
readclaim reading reads ready real really rec receive received recent recharge recognised
recognizer recommended recommendedpower reconnect record recorded records recover rect red ref
refills refresh refreshes region regionu relief relocate relocated remind replace reply report
required research reserve reset resetem resource resources restocked restore restorefuel result
result's results retry return returns reward rewards rgb rich right rival road rogressbar room
rose round routine routines row rows rozmiar rozmiaru rozmiarze rozmowa rozpoznany rss ruck
rule ruler rules runda safe saga sale same sample sandbox sandboxes sandboxie saved says scale
scan scanner scene score scout screen search searching second seconds see seen segoe select
selectall selected self send sender's sending sendtroops sent separate set settings settled
shadow shape share shelter shield shields shop shop's short shortest show shown shows side
siege signal siren sit size sized skala skip sklep sklepy skopiowane skrzynka skrzynkach
skrzynki slider sliding slot slots small smart so sobota sojusz sojusznika sojusznikom sojuszu
sold some spaces spawn spawns special speed speedup speedups spelling spend split spot spoza
sprawdzam sprawdzone squad squads square stable stale stamp stan stands stanu stany start
startfile starts startswith state state' stateruler statistics statm status statystyki step
steps sticky still stock stoi stopped str streak strftime strip stuck sub subtab subtabs sum
summary sundays super supersupplies supplies supply support sure surowce survival survivor
survivors suwaki svs sweep swords system szkolenie szkoli szpital szukaj szukam tab tabs tag
tags tak take taken takiego tap tapanywhere tapblankarea tapped taps taptoentertext tarcza
tarcze tarczy target task task's tasks tate team teaming teamupjoiner tech technologia
technologie techs techs' tego tekstu teleport template templates teraz test tests text than
that the their them then there these they they're thing this those through tick ticked ticket
tier tile till time timed timelimited timeout timer times tips title tmp to today today's todo
toexplore toggle toku too toobtain top topmost topup total totalitems totalrss touch town trade
trafia train training trainingqueue translate treas treasure treearea treeview tries troop
troops troops' truck trucka trucki trucks trusted trwa tryb trzy trzymanie turkish twin two
twojej txt tylko typ type tyrant uint ulubione uncertain under undertake unicodedata unit units
unitsrecommended universal unknown unknown' unmatched unrecognized unstable until unverified up
upgradeunits upon upper uruchamianie usage use used useitem user ustaw ustawienia ustawieniach
uszkodzony utf va's valiant value values varm verification verified version vertical very vic
victor victory vip vipexclusives viplevel vippoints viror visible visual wait waits walki want
war warehouse warfrenzy warmup warrior wars was way wczytany we we're weave weekly weeklydeal
well went what wheel when where which while white who whole whose why widok width wiek wiersz
wierzchu will win window window's windows with without wklej wojsk wojska wojsko wolne wood
word words work working world worldchat worth worthus wpisywanie wpisz wracam writer written
wrong wstecz wstrzymane wszystkie wtorek wybierz wyboru wybrane wycinek wydarzenie wykonana
wyleczone wymaga wynik wyszukiwanie wywiad wzorca wzorce wzorzec yellow yes yet you you're your
zablokowana zadania zainstalowany zakazany zakup zamykam zapas zapas' zapasy zapisane
zapisanych zapisie zapisu zasad zasoby zatrzymana zatrzymane zatwierdzenie zazakhan zaznacz
zbieranie zbyt zdarzenia zebra zebrane zent zeruj zgodne zmieniony zminimalizowane zmniejsza
znalezione znane znowu zom zombie zombies zoom zoomed zrobienia zrobione zrzutu zrzuty
zweryfikowanego
""".split())
